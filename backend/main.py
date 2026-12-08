import os, json, asyncio
from contextlib import asynccontextmanager
from uuid import UUID
from typing import Literal
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Depends, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from psycopg_pool import ConnectionPool
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
load_dotenv()
pool = None
@asynccontextmanager
async def lifespan(app):
    global pool
    pool = ConnectionPool(os.environ['DATABASE_URL'], min_size=1,max_size=8,kwargs={'row_factory':dict_row,'prepare_threshold':None},open=False)
    pool.open(); pool.wait(timeout=15)
    yield
    pool.close()
app=FastAPI(title='BeanRow API',lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=os.getenv('ALLOWED_ORIGINS','http://localhost:5173').split(','),allow_methods=['GET','POST','PATCH'],allow_headers=['Authorization','Content-Type','X-Restaurant'])
def user(authorization: str=Header(default='')):
    if not authorization.startswith('Bearer '): raise HTTPException(401,'Sign in required')
    try:
        r=httpx.get(os.environ['SUPABASE_URL'].rstrip('/')+'/auth/v1/user',headers={'apikey':os.environ['SUPABASE_ANON_KEY'],'Authorization':authorization},timeout=10)
    except httpx.RequestError: raise HTTPException(503,'Authentication unavailable')
    if r.status_code!=200: raise HTTPException(401,'Invalid or expired session')
    return UUID(r.json()['id'])
def scope(uid=Depends(user),x_restaurant:UUID|None=Header(default=None)):
    with pool.connection() as c:
        r=c.execute('select restaurant_id,role from members where user_id=%s and (%s::uuid is null or restaurant_id=%s) order by restaurant_id limit 1',(uid,x_restaurant,x_restaurant)).fetchone()
    if not r: raise HTTPException(403,'Create or join a restaurant first')
    return r

def permit(s,*roles):
    if s['role'] not in roles: raise HTTPException(403,'Insufficient permissions')
class Setup(BaseModel):
    name:str=Field(min_length=1,max_length=100)
@app.get('/health')
def health(): return {'status':'ok'}
@app.post('/setup')
def setup(body:Setup,uid=Depends(user)):
    with pool.connection() as c:
        rid=c.execute('insert into restaurants(name,owner_id) values(%s,%s) returning id',(body.name,uid)).fetchone()['id']
        c.execute('insert into members values(%s,%s,%s)',(rid,uid,'owner'))
        c.execute('insert into branches(restaurant_id,name) values(%s,%s)',(rid,'Main outlet'))
        for n,p,cat,icon in [('Classic burger',299,'Mains','🍔'),('Margherita pizza',349,'Mains','🍕'),('Iced coffee',149,'Drinks','🧋'),('Garden fresh bowl',249,'Mains','🥗'),('Chocolate brownie',189,'Desserts','🍫'),('Lemon cooler',129,'Drinks','🍋')]:
            c.execute('insert into menu(restaurant_id,name,price,cat,icon) values(%s,%s,%s,%s,%s)',(rid,n,p,cat,icon))
    return {'id':rid}
@app.get('/restaurants')
def restaurants(uid=Depends(user)):
    with pool.connection() as c: return c.execute('select r.id,r.name,m.role from restaurants r join members m on r.id=m.restaurant_id where m.user_id=%s',(uid,)).fetchall()
def snapshot(rid):
    with pool.connection() as c:
        branches=c.execute('select id,name from branches where restaurant_id=%s order by name',(rid,)).fetchall()
        menu=c.execute('select id,name,price,cat,icon from menu where restaurant_id=%s and available order by name',(rid,)).fetchall()
        orders=c.execute('select id,branch_id,table_no as table,items,total,status,method,payment_status,created_at from orders where restaurant_id=%s order by id desc limit 200',(rid,)).fetchall()
        staff=c.execute('select id,name,role,on_shift from staff where restaurant_id=%s order by name',(rid,)).fetchall()
        stats=c.execute("select count(*) as count,coalesce(sum(total) filter(where payment_status='paid'),0) as revenue from orders where restaurant_id=%s and created_at>=date_trunc('day',now() at time zone 'Asia/Kolkata') at time zone 'Asia/Kolkata'",(rid,)).fetchone()
    for o in orders: o['items']=' · '.join(f"{i['quantity']}× {i['name']}" for i in o['items'])
    return dict(branches=branches,menu=menu,orders=orders,staff=staff,stats=stats)
@app.get('/workspace')
def workspace(s=Depends(scope)): return snapshot(s['restaurant_id'])
class Line(BaseModel):
    id:UUID
    quantity:int=Field(ge=1,le=99)
class Order(BaseModel):
    branch_id:UUID
    table:int=Field(ge=1,le=12)
    items:list[Line]=Field(min_length=1,max_length=100)
    method:Literal['Cash','UPI','Card']
@app.post('/orders')
def order(body:Order,s=Depends(scope)):
    permit(s,'owner','manager','cashier','service'); rid=s['restaurant_id']
    with pool.connection() as c:
        if not c.execute('select 1 from branches where id=%s and restaurant_id=%s',(body.branch_id,rid)).fetchone(): raise HTTPException(404,'Branch not found')
        items=[]; total=0
        for line in body.items:
            f=c.execute('select name,price from menu where id=%s and restaurant_id=%s and available',(line.id,rid)).fetchone()
            if not f: raise HTTPException(400,'Menu item unavailable')
            items.append(dict(name=f['name'],price=f['price'],quantity=line.quantity)); total+=f['price']*line.quantity
        return c.execute('insert into orders(restaurant_id,branch_id,table_no,items,total,method) values(%s,%s,%s,%s,%s,%s) returning id,total,method,payment_status',(rid,body.branch_id,body.table,Jsonb(items),total,body.method)).fetchone()
@app.patch('/orders/{oid}/advance')
def advance(oid:int,s=Depends(scope)):
    permit(s,'owner','manager','cashier','kitchen','service')
    with pool.connection() as c:
        o=c.execute('update orders set status=status+1 where id=%s and restaurant_id=%s and status<4 returning id,status',(oid,s['restaurant_id'])).fetchone()
        if not o: raise HTTPException(404,'Open order not found')
        return o
@app.patch('/orders/{oid}/cash')
def cash(oid:int,s=Depends(scope)):
    permit(s,'owner','manager','cashier')
    with pool.connection() as c:
        o=c.execute("update orders set payment_status='paid' where id=%s and restaurant_id=%s and method='Cash' and payment_status='unpaid' returning id,total",(oid,s['restaurant_id'])).fetchone()
        if not o: raise HTTPException(409,'Unpaid cash order not found')
        return o
class Named(BaseModel): name:str=Field(min_length=1,max_length=100)
class MenuItem(Named):
    price:int=Field(ge=0,le=1000000)
    cat:str=Field(min_length=1,max_length=50)
    icon:str=Field(default='🍽️',max_length=20)
@app.post('/menu')
def menu(body:MenuItem,s=Depends(scope)):
    permit(s,'owner','manager')
    with pool.connection() as c: return c.execute('insert into menu(restaurant_id,name,price,cat,icon) values(%s,%s,%s,%s,%s) returning id',(s['restaurant_id'],body.name,body.price,body.cat,body.icon)).fetchone()
@app.post('/branches')
def branch(body:Named,s=Depends(scope)):
    permit(s,'owner','manager')
    with pool.connection() as c: return c.execute('insert into branches(restaurant_id,name) values(%s,%s) returning id',(s['restaurant_id'],body.name)).fetchone()
class Staff(Named): role:Literal['manager','cashier','kitchen','service']
@app.post('/staff')
def staff(body:Staff,s=Depends(scope)):
    permit(s,'owner','manager')
    with pool.connection() as c: return c.execute('insert into staff(restaurant_id,name,role) values(%s,%s,%s) returning id',(s['restaurant_id'],body.name,body.role)).fetchone()
@app.patch('/staff/{sid}/shift')
def shift(sid:UUID,s=Depends(scope)):
    permit(s,'owner','manager')
    with pool.connection() as c:
        r=c.execute('update staff set on_shift=not on_shift where id=%s and restaurant_id=%s returning id,on_shift',(sid,s['restaurant_id'])).fetchone()
        if not r: raise HTTPException(404,'Staff not found')
        return r
class Member(BaseModel): user_id:UUID; role:Literal['manager','cashier','kitchen','service']
@app.post('/members')
def member(body:Member,s=Depends(scope)):
    permit(s,'owner')
    with pool.connection() as c: c.execute('insert into members values(%s,%s,%s) on conflict do nothing',(s['restaurant_id'],body.user_id,body.role))
    return {'ok':True}
