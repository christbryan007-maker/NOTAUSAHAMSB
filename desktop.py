import os, sys, json, sqlite3, tempfile, base64, io
from datetime import date
from PIL import Image, ImageOps
import webview
import app as core
import direct_print

class Api:
 def printers(self):
  try: return {'ok':True,**direct_print.printers()}
  except Exception as e: return {'ok':False,'error':str(e)}
 def print_invoice(self,d,printer,paper,left_mm=0):
  try:
   self.validate(d)
   with core.connect() as db: d['business']=core.latest_business(db,d['business_id'])
   direct_print.print_invoice(d,printer,paper,core.create_pdf,left_mm)
   return {'ok':True,'warning':core.npwp_warning(d)}
  except Exception as e: return {'ok':False,'error':str(e)}
 def businesses(self):
  with core.connect() as db: return [json.loads(row[0]) for row in db.execute('SELECT data FROM businesses ORDER BY id')]
 def customers(self):
  with core.connect() as db: return core.customer_rows(db)
 def next_number(self,i):
  i=int(i); b=self.businesses()[i]; prefix=b.get('prefix') or 'INV'; base=prefix+'-'+date.today().strftime('%Y%m%d')+'-'
  with core.connect() as db: existing=[r[0] for r in db.execute('SELECT number FROM invoices WHERE number LIKE ?', (base+'%',))]
  seq=max([int(x[len(base):]) for x in existing if x[len(base):].isdigit()] or [0])+1
  return base+str(seq).zfill(3)
 def history(self):
  with core.connect() as db:
   result=[]
   for id,num,cust,dt,biz,raw in db.execute('SELECT id,number,customer,date,business,data FROM invoices ORDER BY id DESC'):
    try:
     data=json.loads(raw); total=str(core.calc(data)[-1]); biz=core.latest_business(db,data['business_id'])['name']
    except Exception: total='0'
    result.append(dict(id=id,number=num,customer=cust,date=dt,business=biz,total=total))
   return result
 def get_invoice(self,id):
  with core.connect() as db:
   row=db.execute('SELECT data FROM invoices WHERE id=?',(int(id),)).fetchone()
   if not row:return None
   data=json.loads(row[0]);data['business']=core.latest_business(db,data['business_id']);return data
 def validate(self,d):
  if not d.get('number','').strip() or not d.get('customer','').strip() or not d.get('items'): raise ValueError('Isi nomor invoice, nama pelanggan, dan minimal satu barang.')
  try: date.fromisoformat(d.get('date',''))
  except ValueError: raise ValueError('Tanggal invoice tidak valid.')
  for item in d['items']:
   if not item.get('name','').strip(): raise ValueError('Nama barang wajib diisi pada setiap baris.')
   q,p,v=(core.dec(item.get(k)) for k in ('qty','price','discount'))
   if q<=0 or p<0 or not 0<=v<=100: raise ValueError('Jumlah harus lebih dari nol, harga tidak negatif, dan diskon barang 0–100%.')
  core.calc(d)
 def save_invoice(self,d,id=None):
  try:
   self.validate(d)
   with core.connect() as db:
    d['business']=core.latest_business(db,d['business_id'])
    if core.duplicate_for_business(db,d['number'],d['business_id'],id): raise ValueError('Nomor invoice sudah digunakan usaha ini. Gunakan nomor lain.')
    vals=(d['number'],d['customer'],d['date'],d['business']['name'],json.dumps(core.invoice_for_storage(d),ensure_ascii=False))
    if id: db.execute('UPDATE invoices SET number=?,customer=?,date=?,business=?,data=? WHERE id=?',vals+(id,))
    else: id=db.execute('INSERT INTO invoices(number,customer,date,business,data) VALUES(?,?,?,?,?)',vals).lastrowid
    core.remember_customer(db,d); db.commit()
   return {'ok':True,'id':id}
  except Exception as e: return {'ok':False,'error':str(e)}
 def remove_invoice(self,id):
  try:
   with core.connect() as db: db.execute('DELETE FROM invoices WHERE id=?',(int(id),));db.commit()
   return {'ok':True}
  except Exception as e:return {'ok':False,'error':str(e)}
 def save_business(self,i,b):
  try:
   i=int(i)
   if not b.get('name','').strip(): raise ValueError('Nama usaha wajib diisi.')
   if not 0<=core.dec(b.get('tax','0'))<=100: raise ValueError('PPN harus antara 0 dan 100%.')
   with core.connect() as db: db.execute('UPDATE businesses SET data=? WHERE id=?',(json.dumps(b,ensure_ascii=False),i));db.commit()
   return {'ok':True}
  except Exception as e:return {'ok':False,'error':str(e)}
 def choose_logo(self):
  try:
   files=window.create_file_dialog(webview.OPEN_DIALOG,allow_multiple=False,file_types=('Gambar (*.png;*.jpg;*.jpeg)',))
   if not files:return {'cancelled':True}
   with Image.open(files[0]) as image:
    image=ImageOps.exif_transpose(image);image.thumbnail((1200,1200));image=image.convert('RGBA' if 'A' in image.getbands() else 'RGB');buf=io.BytesIO();image.save(buf,format='PNG',optimize=True)
   return {'ok':True,'logo':base64.b64encode(buf.getvalue()).decode()}
  except Exception as e:return {'ok':False,'error':str(e)}
 def pdf(self,d,save=False,paper='half'):
  try:
   self.validate(d)
   with core.connect() as db: d['business']=core.latest_business(db,d['business_id'])
   if save:
    path=window.create_file_dialog(webview.SAVE_DIALOG,save_filename=d['number'].replace('/','-')+'.pdf',file_types=('PDF (*.pdf)',))
    if not path:return {'cancelled':True}
    path=path[0] if isinstance(path,(tuple,list)) else path
    if not path.lower().endswith('.pdf'):path += '.pdf'
   else:path=os.path.join(tempfile.gettempdir(),'nota-usaha-preview.pdf')
   core.create_pdf(d,path,paper)
   if not save:os.startfile(path)
   return {'ok':True,'path':path,'warning':core.npwp_warning(d)}
  except Exception as e:return {'ok':False,'error':str(e)}
 def backup(self):
  try:
   path=window.create_file_dialog(webview.SAVE_DIALOG,save_filename='cadangan-nota-'+date.today().isoformat()+'.sqlite3',file_types=('Database (*.sqlite3)',))
   if not path:return {'cancelled':True}
   path=path[0] if isinstance(path,(list,tuple)) else path
   if not path.lower().endswith('.sqlite3'):path += '.sqlite3'
   with core.connect() as source:
    target=sqlite3.connect(path);source.backup(target);target.close()
   return {'ok':True}
  except Exception as e:return {'ok':False,'error':str(e)}
 def restore(self):
  try:
   path=window.create_file_dialog(webview.OPEN_DIALOG,allow_multiple=False,file_types=('Database (*.sqlite3)',))
   if not path:return {'cancelled':True}
   src=sqlite3.connect('file:'+path[0].replace('\\','/')+'?mode=ro',uri=True)
   names={r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
   if not {'businesses','invoices'}<=names or src.execute('PRAGMA integrity_check').fetchone()[0]!='ok':src.close();raise ValueError('File cadangan tidak valid.')
   with core.connect() as dest:src.backup(dest)
   src.close();return {'ok':True}
  except Exception as e:return {'ok':False,'error':str(e)}
if __name__=='__main__':
 core.connect().close(); api=Api(); root=getattr(sys,'_MEIPASS',os.path.dirname(os.path.abspath(__file__))); path=os.path.join(root,'web','index.html'); window=webview.create_window('Nota Usaha',path,js_api=api,width=1400,height=900,min_size=(1000,700),background_color='#f7f5f5'); webview.start(gui='edgechromium',icon=os.path.join(root,'assets','nota-usaha.ico'))
