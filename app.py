import os, sys, json, sqlite3, shutil, tempfile, webbrowser, base64, io
from PIL import Image as PILImage, ImageOps
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import tkinter as tk
import direct_print
from tkinter import ttk, messagebox, filedialog
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether, Image, Flowable, CondPageBreak
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_RIGHT, TA_CENTER
from reportlab.lib.units import mm, inch
from xml.sax.saxutils import escape

APP='Nota Usaha'
DATA=os.path.join(os.environ.get('LOCALAPPDATA',os.path.expanduser('~')), 'NotaUsaha')
os.makedirs(DATA,exist_ok=True)
DB=os.path.join(DATA,'data.sqlite3')
NAMES=['Mitra Sukses Bearing','Rejeki Mitra','Rejeki Makmur','PT MANDIRI SEJAHTERA BEARINDO']
def connect():
 c=sqlite3.connect(DB); c.execute('CREATE TABLE IF NOT EXISTS businesses (id INTEGER PRIMARY KEY, data TEXT NOT NULL)'); c.execute('CREATE TABLE IF NOT EXISTS invoices (id INTEGER PRIMARY KEY, number TEXT, customer TEXT, date TEXT, business TEXT, data TEXT NOT NULL)')
 for i,n in enumerate(NAMES):
  c.execute('INSERT OR IGNORE INTO businesses VALUES (?,?)',(i,json.dumps(dict(name=n,address='',npwp='',bank='',account='',holder='',tax='11' if i==3 else '0',prefix=['MSB','RM','RMK','PTMSB'][i]))))
 asset_dir=os.path.join(getattr(sys,'_MEIPASS',os.path.dirname(os.path.abspath(__file__))),'assets')
 for business_id,asset_name in [(0,'mitra-sukses-bearing.png'),(1,'rejeki-mitra-v2.png'),(2,'rejeki-makmur.png'),(3,'pt-mandiri-sejahtera-bearindo.png')]:
  row=c.execute('SELECT data FROM businesses WHERE id=?',(business_id,)).fetchone(); settings=json.loads(row[0])
  logo_path=os.path.join(asset_dir,asset_name)
  if not settings.get('_bundled_logo_revision') and os.path.isfile(logo_path):
   old_logo=settings.get('logo',''); previous_default=''
   legacy_path=os.path.join(asset_dir,'rejeki-mitra.png')
   if business_id==1 and os.path.isfile(legacy_path):
    with open(legacy_path,'rb') as f: previous_default=base64.b64encode(f.read()).decode('ascii')
   user_deleted=(business_id==1 and settings.get('_rejeki_logo_initialized') and not old_logo)
   if not user_deleted and (not old_logo or (business_id==1 and old_logo==previous_default)):
    with open(logo_path,'rb') as f: settings['logo']=base64.b64encode(f.read()).decode('ascii')
   settings['_bundled_logo_revision']=1
   if business_id==1: settings['_rejeki_logo_initialized']=True
   c.execute('UPDATE businesses SET data=? WHERE id=?',(json.dumps(settings,ensure_ascii=False),business_id))
 is_new=c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='customers'").fetchone() is None
 c.execute('CREATE TABLE IF NOT EXISTS customers (name TEXT PRIMARY KEY COLLATE NOCASE, address TEXT NOT NULL DEFAULT \"\")')
 for raw, in (c.execute('SELECT data FROM invoices ORDER BY id DESC').fetchall() if is_new else []):
  try:
   d=json.loads(raw); name=d.get('customer','').strip()
   if name: c.execute('INSERT OR IGNORE INTO customers(name,address) VALUES(?,?)',(name,d.get('customer_address','').strip()))
  except (ValueError,TypeError,AttributeError): pass
 c.commit(); return c
def customer_rows(db):
 rows=db.execute('SELECT name,address FROM customers ORDER BY name COLLATE NOCASE').fetchall(); result=[]
 for name,address in rows:
  count,last=db.execute('SELECT count(*),max(date) FROM invoices WHERE customer=? COLLATE NOCASE',(name,)).fetchone(); result.append(dict(name=name,address=address,count=count,last=last or ''))
 return result
def remember_customer(db,d):
 name=d.get('customer','').strip(); address=d.get('customer_address','').strip()
 if name: db.execute('INSERT INTO customers(name,address) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET address=excluded.address',(name,address))
def latest_business(db,business_id):
 row=db.execute('SELECT data FROM businesses WHERE id=?',(int(business_id),)).fetchone()
 if not row: raise ValueError('Usaha tidak ditemukan di pengaturan.')
 return json.loads(row[0])
def duplicate_for_business(db,number,business_id,exclude_id=None):
 for saved_id,raw in db.execute('SELECT id,data FROM invoices WHERE number=? AND id!=?',(number,exclude_id or -1)):
  try:
   if int(json.loads(raw).get('business_id',-1))==int(business_id): return True
  except (ValueError,TypeError): pass
 return False
def invoice_for_storage(d):
 stored=dict(d);stored['business']={k:v for k,v in d['business'].items() if k!='logo'}
 return stored
def dec(v):
 try: return Decimal(str(v or '0').replace(',','.'))
 except InvalidOperation: raise ValueError('Masukkan angka yang valid. Gunakan titik untuk desimal, tanpa pemisah ribuan.')
def money(v): return 'Rp '+format(int(Decimal(v).quantize(Decimal('1'),rounding=ROUND_HALF_UP)),',').replace(',','.')
def calc(d):
 subtotal=sum((dec(x['qty'])*dec(x['price'])*(1-dec(x['discount'])/100) for x in d['items']),Decimal(0))
 disc=dec(d['discount']); freight=dec(d['freight']); pct=dec(d['tax']) if d['business_id']==3 else Decimal(0)
 if any(v<0 for v in (subtotal,disc,freight,pct)) or disc>subtotal or pct>100: raise ValueError('Periksa diskon, ongkos kirim, dan PPN. Diskon tidak boleh melebihi subtotal; PPN 0–100%.')
 tax=((subtotal-disc)*pct/100).quantize(Decimal('1'),rounding=ROUND_HALF_UP)
 return subtotal,disc,tax,freight,subtotal-disc+tax+freight
def npwp_warning(d):
 return 'NPWP PT belum tercantum pada invoice. Isi NPWP di Pengaturan Usaha agar muncul pada PDF.' if d.get('business_id')==3 and not d.get('business',{}).get('npwp','').strip() else ''
def ptext(v): return escape(str(v or '')).replace('\n','<br/>')
class FillInvoiceMiddle(Flowable):
 def __init__(self, footer_parts):
  Flowable.__init__(self); self.footer_parts=footer_parts
 def wrap(self,available_width,available_height):
  needed=0
  for part in self.footer_parts:
   _,h=part.wrap(available_width,available_height);needed+=h+part.getSpaceBefore()+part.getSpaceAfter()
  self.height=max(0,available_height-needed-2);self.width=available_width
  return self.width,self.height
 def draw(self): pass

class TrackingInvoiceTable(Table):
 def __init__(self,*args,tracker=None,**kwargs):
  self.tracker=tracker;super().__init__(*args,**kwargs)
 def split(self,available_width,available_height):
  pieces=super().split(available_width,available_height)
  for piece in pieces:
   if isinstance(piece,TrackingInvoiceTable):piece.tracker=self.tracker
  return pieces
 def drawOn(self,canvas,x,y,_sW=0):
  if self.tracker is not None:self.tracker['page']=canvas.getPageNumber()
  return super().drawOn(canvas,x,y,_sW)

class FinalInvoiceRow(Flowable):
 def __init__(self,header,row,widths,full_style,row_style,tracker):
  Flowable.__init__(self);self.header=header;self.row=row;self.widths=widths;self.full_style=full_style;self.row_style=row_style;self.tracker=tracker
 def wrap(self,available_width,available_height):
  repeat=self.canv.getPageNumber()!=self.tracker.get('page')
  self.table=Table([self.header,self.row] if repeat else [self.row],colWidths=self.widths,style=self.full_style if repeat else self.row_style,hAlign='LEFT')
  return self.table.wrap(available_width,available_height)
 def draw(self):self.table.drawOn(self.canv,-6,0)

def footer_height(parts,width,height):
 return sum(part.wrap(width,height)[1]+part.getSpaceBefore()+part.getSpaceAfter() for part in parts)

def company_box(content,border):
 return Table([[content]],colWidths=[178*mm],hAlign='LEFT',cornerRadii=[7,7,7,7],style=TableStyle([('BACKGROUND',(0,0),(-1,-1),colors.HexColor('#fff8f8')),('BOX',(0,0),(-1,-1),.6,colors.HexColor('#ead3d6')),('LINEBEFORE',(0,0),(0,-1),2,colors.HexColor('#b92735')),('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),6),('RIGHTPADDING',(0,0),(-1,-1),5),('TOPPADDING',(0,0),(-1,-1),3),('BOTTOMPADDING',(0,0),(-1,-1),3)]))

def create_pdf(d,path,paper='half'):
 if paper=='half': return create_pdf_half(d,path)
 if paper not in ('full','a4'): raise ValueError('Ukuran kertas tidak dikenal.')
 b=d['business']; subtotal,disc,tax,freight,total=calc(d)
 red=colors.HexColor('#b92735'); ink=colors.HexColor('#282529'); muted=colors.HexColor('#71696b'); border=colors.HexColor('#eadfe0'); pale=colors.HexColor('#fbf3f3')
 styles=getSampleStyleSheet()
 styles.add(ParagraphStyle(name='InvSmall',fontName='Helvetica',fontSize=8.5,leading=12,textColor=ink,spaceAfter=0))
 styles.add(ParagraphStyle(name='InvItem',fontName='Helvetica',fontSize=8.5,leading=11.5,textColor=ink))
 styles.add(ParagraphStyle(name='InvItemRight',fontName='Helvetica',fontSize=8.5,leading=11.5,textColor=ink,alignment=TA_RIGHT))
 styles.add(ParagraphStyle(name='InvItemCenter',fontName='Helvetica',fontSize=8.5,leading=11.5,textColor=ink,alignment=TA_CENTER))
 styles.add(ParagraphStyle(name='InvMuted',fontName='Helvetica',fontSize=8,leading=11,textColor=muted))
 styles.add(ParagraphStyle(name='InvLabel',fontName='Helvetica-Bold',fontSize=7.3,leading=10,textColor=red))
 styles.add(ParagraphStyle(name='InvLabelCenter',fontName='Helvetica-Bold',fontSize=7.3,leading=10,textColor=red,alignment=TA_CENTER))
 styles.add(ParagraphStyle(name='InvLabelRight',fontName='Helvetica-Bold',fontSize=7.3,leading=10,textColor=red,alignment=TA_RIGHT))
 styles.add(ParagraphStyle(name='InvTableLabel',fontName='Helvetica-Bold',fontSize=8,leading=11,textColor=colors.white))
 styles.add(ParagraphStyle(name='InvTableLabelCenter',fontName='Helvetica-Bold',fontSize=8,leading=11,textColor=colors.white,alignment=TA_CENTER))
 styles.add(ParagraphStyle(name='InvTableLabelRight',fontName='Helvetica-Bold',fontSize=8,leading=11,textColor=colors.white,alignment=TA_RIGHT))
 styles.add(ParagraphStyle(name='InvTotalWhite',fontName='Helvetica-Bold',fontSize=13,leading=16,textColor=colors.white,alignment=TA_RIGHT))
 styles.add(ParagraphStyle(name='InvName',fontName='Helvetica-Bold',fontSize=11,leading=14,textColor=ink))
 styles.add(ParagraphStyle(name='InvCompanyCenter',fontName='Helvetica-Bold',fontSize=13,leading=17,textColor=colors.HexColor('#861a25'),alignment=TA_CENTER))
 styles.add(ParagraphStyle(name='InvCompanyDetailsCenter',fontName='Helvetica',fontSize=8.5,leading=11,textColor=muted,alignment=TA_CENTER))
 styles.add(ParagraphStyle(name='InvCompanyLeft',fontName='Helvetica-Bold',fontSize=11,leading=14,textColor=colors.HexColor('#861a25')))
 styles.add(ParagraphStyle(name='InvCompanyDetailsLeft',fontName='Helvetica',fontSize=8,leading=11,textColor=muted))
 styles.add(ParagraphStyle(name='InvTitleRight',fontName='Helvetica-Bold',fontSize=19 if int(d['business_id'])==3 else 28,leading=25 if int(d['business_id'])==3 else 32,textColor=red,alignment=TA_RIGHT))
 styles.add(ParagraphStyle(name='InvTitle',fontName='Helvetica-Bold',fontSize=26 if paper=='a4' else 21,leading=30 if paper=='a4' else 26,textColor=red,alignment=TA_CENTER))
 styles.add(ParagraphStyle(name='InvRight',fontName='Helvetica',fontSize=8.5,leading=12,textColor=ink,alignment=TA_RIGHT))
 styles.add(ParagraphStyle(name='InvTotal',fontName='Helvetica-Bold',fontSize=13,leading=16,textColor=red,alignment=TA_RIGHT))
 P=lambda text,style='InvSmall': Paragraph(ptext(text),styles[style])
 page_width,page_height=(9.5*inch,11*inch) if paper=='full' else (210*mm,297*mm); side=(page_width-178*mm)/2
 title='PROFORMA INVOICE' if int(d['business_id'])==3 else 'INVOICE'
 doc=SimpleDocTemplate(path,pagesize=(page_width,page_height),rightMargin=side,leftMargin=side,topMargin=18*mm,bottomMargin=18*mm,title=title+' '+d['number'])
 def page(c,doc):
  c.saveState(); c.setFillColor(red); c.rect(side,page_height-3*mm,178*mm,3*mm,fill=1,stroke=0); c.setStrokeColor(border); c.line(side,13*mm,page_width-side,13*mm); c.setFont('Helvetica',7); c.setFillColor(muted); c.drawString(side,9*mm,title+'  |  '+d['number']); c.drawRightString(page_width-side,9*mm,'Halaman '+str(doc.page))
  if doc.page>1: c.setFont('Helvetica-Bold',7); c.drawString(side,page_height-10*mm,'LANJUTAN  |  '+d['number'])
  c.restoreState()
 story=[]
 company=[P(b['name'],'InvCompanyLeft')]
 if b.get('address'): company.append(P(b['address'],'InvCompanyDetailsLeft'))
 if b.get('npwp'): company.append(P('NPWP: '+b['npwp'],'InvCompanyDetailsLeft'))
 logo=b.get('logo','')
 if logo:
  try:
   img=Image(io.BytesIO(base64.b64decode(logo)),width=26*mm,height=22*mm,kind='proportional'); img.hAlign='LEFT'
   company=Table([[img,company]],colWidths=[30*mm,65*mm],style=TableStyle([('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),3),('TOPPADDING',(0,0),(-1,-1),0),('BOTTOMPADDING',(0,0),(-1,-1),0)]))
  except Exception: pass
 head=Table([[company,Paragraph(title,styles['InvTitleRight'])]],colWidths=[100*mm,78*mm],style=TableStyle([('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0),('TOPPADDING',(0,0),(-1,-1),0),('BOTTOMPADDING',(0,0),(-1,-1),9),('LINEBELOW',(0,0),(-1,-1),.65,red)]))
 story.extend([head,Spacer(1,6*mm)])
 billing=[P('NAMA PELANGGAN','InvLabel'),Spacer(1,2*mm),P(d['customer'],'InvName')]
 if d['customer_address']: billing.append(P(d['customer_address'],'InvMuted'))
 billing=Table([[billing]],colWidths=[87*mm],style=TableStyle([('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0),('TOPPADDING',(0,0),(-1,-1),0),('BOTTOMPADDING',(0,0),(-1,-1),0)]))
 metadata=Table([[P('NOMOR','InvLabel'),P('TANGGAL','InvLabel')],[P(d['number']),P(date.fromisoformat(d['date']).strftime('%d-%m-%Y'))],[P('PEMBAYARAN','InvLabel'),P('PENGIRIMAN VIA','InvLabel')],[P(d['terms']),P(d.get('shipping_via',''))]],colWidths=[48*mm,35*mm]); metadata.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),0),('BOTTOMPADDING',(0,0),(-1,-1),4),('TOPPADDING',(0,0),(-1,-1),0)]))
 intro=Table([[billing,metadata]],colWidths=[95*mm,83*mm]); intro.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0)])); story.extend([intro,Spacer(1,5*mm)])
 hl='InvTableLabel';hc='InvTableLabelCenter';hr='InvTableLabelRight'
 rows=[[P('Item',hl),P('Item description',hl),P('Qty',hc),P('Unit price',hr),P('Disc',hc),P('Jumlah',hr)]]
 for x in d['items']:
  amount=dec(x['qty'])*dec(x['price'])*(1-dec(x['discount'])/100)
  item='<b>'+ptext(x['name'])+'</b>'
  rows.append([Paragraph(item,styles['InvItem']),P(x.get('description',''),'InvItem'),P(x['qty'],'InvItemCenter'),P(money(dec(x['price'])),'InvItemRight'),P(str(x['discount'])+'%','InvItemCenter'),P(money(amount),'InvItemRight')])
 widths=[42*mm,44*mm,14*mm,30*mm,12*mm,36*mm]; full_style=TableStyle([('LEFTPADDING',(0,0),(0,-1),4),('BACKGROUND',(0,0),(-1,0),pale),('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LINEBELOW',(0,0),(-1,0),.8,red),('LINEBELOW',(0,1),(-1,-1),.35,border),('TOPPADDING',(0,0),(-1,0),6),('BOTTOMPADDING',(0,0),(-1,0),6),('TOPPADDING',(0,1),(-1,-1),5),('BOTTOMPADDING',(0,1),(-1,-1),5)]); row_style=TableStyle([('LEFTPADDING',(0,0),(0,-1),4),('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LINEBELOW',(0,0),(-1,-1),.35,border),('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5)])
 full_style.add('BACKGROUND',(0,0),(-1,0),red)
 full_style.add('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#faf5f5')])
 tracker={}; table=TrackingInvoiceTable(rows[:-1],colWidths=widths,repeatRows=1,hAlign='CENTER',style=full_style,tracker=tracker);story.append(table)
 sums=[['Subtotal',money(subtotal)],['Diskon',money(disc)]]
 if d['business_id']==3: sums.append(['PPN ('+str(d['tax'])+'%)',money(tax)])
 sums += [['Ongkos kirim',money(freight)],['TOTAL INVOICE',money(total)]]
 summary=Table([[P(k,'InvTableLabel' if k=='TOTAL INVOICE' else 'InvMuted'),P(v,'InvTotalWhite' if k=='TOTAL INVOICE' else 'InvRight')] for k,v in sums],colWidths=[36*mm,45*mm],hAlign='RIGHT'); summary.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LINEABOVE',(0,-1),(-1,-1),.9,red),('BACKGROUND',(0,-1),(-1,-1),red),('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5),('TOPPADDING',(0,-1),(-1,-1),10),('BOTTOMPADDING',(0,-1),(-1,-1),10)])); summary_gap=Spacer(1,4*mm)
 payment=[P('INFORMASI PEMBAYARAN','InvLabel'),Spacer(1,2*mm)]
 if b.get('bank'): payment.append(P(b['bank']))
 if b.get('account'): payment.append(P('No. rekening: '+b['account']))
 if b.get('holder'): payment.append(P('Atas nama: '+b['holder']))
 if d['notes']: payment.extend([Spacer(1,5*mm),P('CATATAN','InvLabel'),Spacer(1,2*mm),P(d['notes'])])
 sig=lambda name:[P(name,'InvLabel'),Spacer(1,12*mm),P('________________________','InvMuted'),P('Tanggal: __________________','InvMuted')]
 summary_row=Table([[payment,summary]],colWidths=[97*mm,81*mm],style=TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0),('TOPPADDING',(0,0),(-1,-1),0),('BOTTOMPADDING',(0,0),(-1,-1),0)])); footer=Table([[P(''),sig('HORMAT KAMI'),sig('DITERIMA OLEH')]],colWidths=[76*mm,51*mm,51*mm],style=TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),4),('TOPPADDING',(0,0),(-1,-1),0),('BOTTOMPADDING',(0,0),(-1,-1),0)])); footer_parts=[summary_row,summary_gap,footer]; row_gap=Spacer(1,5*mm); last=FinalInvoiceRow(rows[0],rows[-1],widths,full_style,row_style,tracker); reserve=Table([rows[0],rows[-1]],colWidths=widths,style=full_style).wrap(doc.width,doc.height)[1]+row_gap.height+footer_height(footer_parts,doc.width,doc.height)+2;story.extend([CondPageBreak(reserve),last,row_gap]); story.extend([] if paper=='a4' else [FillInvoiceMiddle(footer_parts)]); story.append(KeepTogether(footer_parts)); doc.build(story,onFirstPage=page,onLaterPages=page)

def create_pdf_half(d,path):
 b=d['business']; subtotal,disc,tax,freight,total=calc(d); width,height=9.5*inch,5.5*inch; side=(width-178*mm)/2
 red=colors.HexColor('#b92735'); ink=colors.HexColor('#282529'); muted=colors.HexColor('#71696b'); border=colors.HexColor('#eadfe0'); pale=colors.HexColor('#fbf3f3')
 styles=getSampleStyleSheet()
 for name,font,size,lead,color,align in [('HBody','Helvetica',8.5,10.5,ink,0),('HItem','Helvetica',8,10,ink,0),('HItemRight','Helvetica',8,10,ink,2),('HItemCenter','Helvetica',8,10,ink,1),('HMuted','Helvetica',8,9.5,muted,0),('HLabel','Helvetica-Bold',7.5,9.5,red,0),('HLabelCenter','Helvetica-Bold',7.5,9.5,red,1),('HLabelRight','Helvetica-Bold',7.5,9.5,red,2),('HName','Helvetica-Bold',9.5,11.5,ink,0),('HTitle','Helvetica-Bold',15,18,red,1),('HRight','Helvetica',8.5,10.5,ink,2),('HTotal','Helvetica-Bold',10,12,red,2)]: styles.add(ParagraphStyle(name=name,fontName=font,fontSize=size,leading=lead,textColor=color,alignment=align))
 styles.add(ParagraphStyle(name='HHeaderTitle',fontName='Helvetica-Bold',fontSize=16 if int(d['business_id'])==3 else 21,leading=20 if int(d['business_id'])==3 else 25,textColor=red,alignment=TA_RIGHT))
 styles.add(ParagraphStyle(name='HCompany',fontName='Helvetica-Bold',fontSize=9.5,leading=11.5,textColor=colors.HexColor('#861a25')))
 styles.add(ParagraphStyle(name='HTableLabel',fontName='Helvetica-Bold',fontSize=7.5,leading=9.5,textColor=colors.white))
 styles.add(ParagraphStyle(name='HTableLabelCenter',fontName='Helvetica-Bold',fontSize=7.5,leading=9.5,textColor=colors.white,alignment=TA_CENTER))
 styles.add(ParagraphStyle(name='HTableLabelRight',fontName='Helvetica-Bold',fontSize=7.5,leading=9.5,textColor=colors.white,alignment=TA_RIGHT))
 styles.add(ParagraphStyle(name='HTotalWhite',fontName='Helvetica-Bold',fontSize=10,leading=12,textColor=colors.white,alignment=TA_RIGHT))
 P=lambda text,style='HBody':Paragraph(ptext(text),styles[style])
 title='PROFORMA INVOICE' if int(d['business_id'])==3 else 'INVOICE'
 doc=SimpleDocTemplate(path,pagesize=(width,height),leftMargin=side,rightMargin=side,topMargin=7*mm,bottomMargin=8*mm,title=title+' '+d['number'])
 def page(c,doc):
  c.saveState(); c.setFillColor(red);c.rect(side,height-2*mm,178*mm,1.5*mm,fill=1,stroke=0);c.setFont('Helvetica',6.5);c.setFillColor(muted);c.drawString(side,4*mm,title+'  |  '+d['number']);c.drawRightString(width-side,4*mm,'Halaman '+str(doc.page))
  if doc.page>1: c.setFont('Helvetica-Bold',6.5);c.drawString(side,height-5.5*mm,'LANJUTAN  |  '+d['number'])
  c.restoreState()
 company=[P(b['name'],'HCompany')]
 if b.get('address'):company.append(P(b['address'],'HMuted'))
 if b.get('npwp'):company.append(P('NPWP: '+b['npwp'],'HMuted'))
 if b.get('logo'):
  try:
   logo=Image(io.BytesIO(base64.b64decode(b['logo'])),width=24*mm,height=18*mm,kind='proportional');logo.hAlign='LEFT';company=Table([[logo,company]],colWidths=[28*mm,67*mm],style=TableStyle([('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),2),('TOPPADDING',(0,0),(-1,-1),0),('BOTTOMPADDING',(0,0),(-1,-1),0)]))
  except Exception:pass
 header=Table([[company,Paragraph(title,styles['HHeaderTitle'])]],colWidths=[100*mm,78*mm],style=TableStyle([('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0),('TOPPADDING',(0,0),(-1,-1),0),('BOTTOMPADDING',(0,0),(-1,-1),3),('LINEBELOW',(0,0),(-1,-1),.65,red)]))
 story=[header,Spacer(1,1.5*mm)]
 billing=[P('NAMA PELANGGAN','HLabel'),P(d['customer'],'HName')]
 if d.get('customer_address'):billing.append(P(d['customer_address'],'HMuted'))
 billing=Table([[billing]],colWidths=[87*mm],style=TableStyle([('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0),('TOPPADDING',(0,0),(-1,-1),0),('BOTTOMPADDING',(0,0),(-1,-1),0)]))
 meta=Table([[P('NOMOR','HLabel'),P('TANGGAL','HLabel')],[P(d['number']),P(date.fromisoformat(d['date']).strftime('%d-%m-%Y'))],[P('PEMBAYARAN','HLabel'),P('PENGIRIMAN VIA','HLabel')],[P(d.get('terms','')),P(d.get('shipping_via',''))]],colWidths=[48*mm,35*mm],style=TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),0),('TOPPADDING',(0,0),(-1,-1),0),('BOTTOMPADDING',(0,0),(-1,-1),0)]))
 info=Table([[billing,meta]],colWidths=[95*mm,83*mm],style=TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0),('TOPPADDING',(0,0),(-1,-1),0),('BOTTOMPADDING',(0,0),(-1,-1),0)]));story.extend([info,Spacer(1,2*mm)])
 rows=[[P('Item','HTableLabel'),P('Item description','HTableLabel'),P('Qty','HTableLabelCenter'),P('Unit price','HTableLabelRight'),P('Disc','HTableLabelCenter'),P('Jumlah','HTableLabelRight')]]
 for item in d['items']:
  amount=dec(item['qty'])*dec(item['price'])*(1-dec(item['discount'])/100);label='<b>'+ptext(item['name'])+'</b>'
  rows.append([Paragraph(label,styles['HItem']),P(item.get('description',''),'HItem'),P(item['qty'],'HItemCenter'),P(money(dec(item['price'])),'HItemRight'),P(str(item['discount'])+'%','HItemCenter'),P(money(amount),'HItemRight')])
 widths=[42*mm,44*mm,14*mm,30*mm,12*mm,36*mm];full_style=TableStyle([('LEFTPADDING',(0,0),(0,-1),4),('BACKGROUND',(0,0),(-1,0),pale),('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LINEBELOW',(0,0),(-1,0),.7,red),('LINEBELOW',(0,1),(-1,-1),.3,border),('TOPPADDING',(0,0),(-1,-1),1),('BOTTOMPADDING',(0,0),(-1,-1),1)]);row_style=TableStyle([('LEFTPADDING',(0,0),(0,-1),4),('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LINEBELOW',(0,0),(-1,-1),.3,border),('TOPPADDING',(0,0),(-1,-1),1),('BOTTOMPADDING',(0,0),(-1,-1),1)])
 full_style.add('BACKGROUND',(0,0),(-1,0),red)
 full_style.add('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#faf5f5')])
 tracker={};table=TrackingInvoiceTable(rows[:-1],colWidths=widths,repeatRows=1,hAlign='CENTER',style=full_style,tracker=tracker);story.append(table)
 payments=[P('INFORMASI PEMBAYARAN','HLabel')]
 if b.get('bank'):payments.append(P(b['bank'],'HMuted'))
 if b.get('account'):payments.append(P('No. rekening: '+b['account'],'HMuted'))
 if b.get('holder'):payments.append(P('Atas nama: '+b['holder'],'HMuted'))
 if d.get('notes'):payments.extend([Spacer(1,1*mm),P('CATATAN','HLabel'),P(d['notes'],'HMuted')])
 sums=[['Subtotal',money(subtotal)],['Diskon',money(disc)]]
 if d['business_id']==3:sums.append(['PPN ('+str(d['tax'])+'%)',money(tax)])
 sums.extend([['Ongkos kirim',money(freight)],['TOTAL INVOICE',money(total)]])
 summary=Table([[P(k,'HTableLabel' if k=='TOTAL INVOICE' else 'HMuted'),P(v,'HTotalWhite' if k=='TOTAL INVOICE' else 'HRight')] for k,v in sums],colWidths=[30*mm,42*mm],style=TableStyle([('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LINEABOVE',(0,-1),(-1,-1),.7,red),('BACKGROUND',(0,-1),(-1,-1),red),('TOPPADDING',(0,0),(-1,-1),1),('BOTTOMPADDING',(0,0),(-1,-1),1)]))
 summary_row=Table([[payments,summary]],colWidths=[106*mm,72*mm],style=TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0),('TOPPADDING',(0,0),(-1,-1),0),('BOTTOMPADDING',(0,0),(-1,-1),0)]));footer_gap=Spacer(1,2*mm)
 sig=lambda label:[P(label,'HLabel'),Spacer(1,7*mm),P('________________________','HMuted'),P('Tanggal: ________________','HMuted')]
 signs=Table([[P(''),sig('HORMAT KAMI'),sig('DITERIMA OLEH')]],colWidths=[76*mm,51*mm,51*mm],style=TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),0),('TOPPADDING',(0,0),(-1,-1),0),('BOTTOMPADDING',(0,0),(-1,-1),0)]));footer_parts=[summary_row,footer_gap,signs];row_gap=Spacer(1,2*mm);last=FinalInvoiceRow(rows[0],rows[-1],widths,full_style,row_style,tracker);reserve=Table([rows[0],rows[-1]],colWidths=widths,style=full_style).wrap(doc.width,doc.height)[1]+row_gap.height+footer_height(footer_parts,doc.width,doc.height)+2;story.extend([CondPageBreak(reserve),last,row_gap,FillInvoiceMiddle(footer_parts),KeepTogether(footer_parts)]);doc.build(story,onFirstPage=page,onLaterPages=page)

class App(tk.Tk):
 def __init__(self):
  super().__init__(); self.iconbitmap(os.path.join(getattr(sys,'_MEIPASS',os.path.dirname(os.path.abspath(__file__))),'assets','nota-usaha.ico')); self.title(APP+' • Proforma Invoice'); self.geometry('1280x820'); self.minsize(1000,700); self.configure(bg='#f7f5f5'); self.db=connect(); self.current_id=None; self.snapshot=None; self.items=[]; self.vars={}; self.setup_style(); self.shell(); self.new()
 def setup_style(self):
  s=ttk.Style(self); s.theme_use('clam')
  s.configure('.',font=('Segoe UI',10),background='#ffffff',foreground='#292529')
  s.configure('TFrame',background='#ffffff'); s.configure('TLabel',background='#ffffff',foreground='#292529')
  s.configure('TButton',font=('Segoe UI',10,'bold'),padding=(14,9),background='#ffffff',foreground='#a41f2b',bordercolor='#e8cdd0',lightcolor='#ffffff',darkcolor='#ffffff',relief='solid',borderwidth=1)
  s.map('TButton',background=[('active','#fff2f3'),('pressed','#f9e5e7')],foreground=[('disabled','#a9a0a1')])
  s.configure('Primary.TButton',background='#b92735',foreground='#ffffff',bordercolor='#b92735',lightcolor='#b92735',darkcolor='#b92735',padding=(18,10))
  s.map('Primary.TButton',background=[('active','#98202c'),('pressed','#7f1a25')],foreground=[('active','#ffffff')])
  s.configure('Title.TLabel',font=('Segoe UI',22,'bold'),foreground='#262125'); s.configure('Heading.TLabel',font=('Segoe UI',12,'bold'),foreground='#30272a')
  s.configure('Muted.TLabel',font=('Segoe UI',10),foreground='#7a7072'); s.configure('Eyebrow.TLabel',font=('Segoe UI',9,'bold'),foreground='#b92735')
  s.configure('Total.TLabel',font=('Segoe UI',19,'bold'),foreground='#a51f2d',background='#fff4f4')
  s.configure('Treeview',font=('Segoe UI',10),rowheight=38,background='#ffffff',fieldbackground='#ffffff',foreground='#302a2b',bordercolor='#eadfe0',borderwidth=1,relief='solid')
  s.map('Treeview',background=[('selected','#fae5e7')],foreground=[('selected','#721b25')])
  s.configure('Treeview.Heading',font=('Segoe UI',9,'bold'),background='#f9f1f1',foreground='#7d4a4e',relief='flat',padding=(8,9)); s.map('Treeview.Heading',background=[('active','#f5e6e7')])
  s.configure('TEntry',padding=7,fieldbackground='#ffffff',bordercolor='#ded4d5',lightcolor='#ded4d5',darkcolor='#ded4d5'); s.map('TEntry',bordercolor=[('focus','#bf3845')],fieldbackground=[('disabled','#f5f2f2')])
  s.configure('TCombobox',padding=6,fieldbackground='#ffffff',bordercolor='#ded4d5',arrowcolor='#a41f2b'); s.map('TCombobox',fieldbackground=[('readonly','#ffffff')])
  s.configure('TNotebook',background='#f7f5f5',borderwidth=0); s.configure('TNotebook.Tab',font=('Segoe UI',10,'bold'),padding=(22,11),background='#f1ebeb',foreground='#75676a',borderwidth=0); s.map('TNotebook.Tab',background=[('selected','#ffffff'),('active','#fceff0')],foreground=[('selected','#b92735')])
 def shell(self):
  bar=ttk.Frame(self,padding=(28,16)); bar.pack(fill='x')
  badge=tk.Label(bar,text='N',bg='#b92735',fg='white',font=('Segoe UI',17,'bold'),width=3,height=1); badge.pack(side='left',padx=(0,12))
  brand=ttk.Frame(bar); brand.pack(side='left'); ttk.Label(brand,text='NOTA USAHA',font=('Segoe UI',12,'bold'),foreground='#a51f2d').pack(anchor='w'); ttk.Label(brand,text='PROFORMA INVOICE',font=('Segoe UI',8,'bold'),foreground='#9b8d8f').pack(anchor='w')
  ttk.Button(bar,text='Pengaturan usaha',command=self.settings).pack(side='right'); ttk.Button(bar,text='Cadangkan data',command=self.backup).pack(side='right',padx=8); ttk.Button(bar,text='Pulihkan data',command=self.restore).pack(side='right')
  tk.Frame(self,bg='#b92735',height=3).pack(fill='x')
  self.tabs=ttk.Notebook(self); self.tabs.pack(fill='both',expand=True,padx=24,pady=(16,18)); self.editor=ttk.Frame(self.tabs,padding=(24,18)); self.history=ttk.Frame(self.tabs,padding=(24,20)); self.tabs.add(self.editor,text='  Buat invoice  '); self.tabs.add(self.history,text='  Riwayat invoice  '); self.customers_tab=ttk.Frame(self.tabs,padding=(24,20)); self.tabs.add(self.customers_tab,text='  Customer  '); self.build_editor(); self.build_history(); self.build_customers()
 def entry(self,parent,key,label,row,col,width=24):
  f=ttk.Frame(parent); f.grid(row=row,column=col,sticky='ew',padx=(0,12),pady=(0,9)); ttk.Label(f,text=label).pack(anchor='w'); v=tk.StringVar(); self.vars[key]=v; e=ttk.Combobox(f,textvariable=v,width=width,values=[x['name'] for x in customer_rows(self.db)]) if key=='customer' else ttk.Entry(f,textvariable=v,width=width); e.pack(fill='x',pady=(3,0));
  if key=='customer': self.customer_combo=e; e.bind('<<ComboboxSelected>>',self.customer_selected)
  if key=='tax': self.tax_entry=e
  return f
 def build_editor(self):
  top=ttk.Frame(self.editor); top.pack(fill='x'); ttk.Label(top,text='Invoice baru',style='Title.TLabel').pack(side='left'); ttk.Button(top,text='+ Invoice baru',command=self.new).pack(side='right'); ttk.Label(self.editor,text='Siapkan penawaran yang rapi dalam beberapa langkah.',style='Muted.TLabel').pack(anchor='w',pady=(0,12))
  ttk.Label(self.editor,text='01   DETAIL INVOICE',style='Eyebrow.TLabel').pack(anchor='w',pady=(0,8)); form=ttk.Frame(self.editor); form.pack(fill='x'); [form.columnconfigure(i,weight=1) for i in range(4)]
  f=ttk.Frame(form); f.grid(row=0,column=0,sticky='ew',padx=(0,12),pady=(0,9)); ttk.Label(f,text='Usaha').pack(anchor='w'); self.biz=tk.StringVar(); cb=ttk.Combobox(f,textvariable=self.biz,values=NAMES,state='readonly'); cb.pack(fill='x',pady=(3,0)); cb.bind('<<ComboboxSelected>>',self.biz_changed)
  for k,l,r,c in [('number','Nomor invoice',0,1),('date','Tanggal (YYYY-MM-DD)',0,2),('terms','Syarat pembayaran',0,3),('customer','Nama pelanggan',1,0),('customer_address','Alamat pelanggan',1,1),('notes','Catatan',1,2),('shipping_via','Pengiriman via',1,3)]: self.entry(form,k,l,r,c)
  ttk.Label(self.editor,text='02   DAFTAR BARANG',style='Eyebrow.TLabel').pack(anchor='w',pady=(5,8)); cols=('name','description','qty','price','discount','amount'); self.table=ttk.Treeview(self.editor,columns=cols,show='headings',height=6,selectmode='browse');
  for k,l,w in [('name','Item',180),('description','Deskripsi',240),('qty','Qty',70),('price','Harga satuan',140),('discount','Disc %',70),('amount','Jumlah',140)]: self.table.heading(k,text=l); self.table.column(k,width=w,anchor='w' if k in ('name','description') else 'e')
  self.table.pack(fill='both',expand=True); self.table.bind('<Double-1>',lambda e:self.item_dialog(True))
  actions=ttk.Frame(self.editor); actions.pack(fill='x',pady=8); ttk.Button(actions,text='+ Tambah barang',command=self.item_dialog).pack(side='left'); ttk.Button(actions,text='Ubah',command=lambda:self.item_dialog(True)).pack(side='left',padx=6); ttk.Button(actions,text='Hapus',command=self.remove_item).pack(side='left')
  bottom=ttk.Frame(self.editor); bottom.pack(fill='x',pady=(5,0));
  for i,(k,l) in enumerate([('discount','Diskon invoice (Rp)'),('freight','Ongkos kirim (Rp)'),('tax','PPN (%)')]): self.entry(bottom,k,l,0,i,18)
  totalbox=tk.Frame(bottom,bg='#fff4f4',padx=18,pady=7); totalbox.grid(row=0,column=3,padx=(12,0),sticky='e'); tk.Label(totalbox,text='TOTAL INVOICE',bg='#fff4f4',fg='#a55b62',font=('Segoe UI',8,'bold')).pack(anchor='e'); self.total_label=ttk.Label(totalbox,text='Rp 0',style='Total.TLabel'); self.total_label.pack(anchor='e'); bottom.columnconfigure(3,weight=1)
  for k in ('discount','freight','tax'): self.vars[k].trace_add('write',lambda *_:self.refresh_total())
  buttons=ttk.Frame(self.editor); buttons.pack(fill='x',pady=(12,0)); ttk.Button(buttons,text='Simpan & buat PDF',command=self.export,style='Primary.TButton').pack(side='left'); ttk.Button(buttons,text='Simpan invoice',command=self.save).pack(side='left',padx=8); ttk.Button(buttons,text='Pratinjau PDF',command=self.preview).pack(side='left'); ttk.Label(buttons,text='Ukuran kertas:').pack(side='left',padx=(18,5)); self.paper=tk.StringVar(value='9,5 × 5,5 inci'); ttk.Combobox(buttons,textvariable=self.paper,values=['9,5 × 5,5 inci','9,5 × 11 inci','A4'],width=16,state='readonly').pack(side='left')
  ttk.Button(buttons,text='Cetak langsung',command=self.print_invoice).pack(side='left',padx=(8,0))
  self.table.pack_forget(); actions.pack_forget(); bottom.pack_forget(); buttons.pack_forget()
  buttons.pack(side='bottom',fill='x',pady=(10,0)); bottom.pack(side='bottom',fill='x',pady=(4,0)); actions.pack(side='bottom',fill='x',pady=8); self.table.pack(fill='both',expand=True)
 def build_history(self):
  ttk.Label(self.history,text='Riwayat invoice',style='Title.TLabel').pack(anchor='w'); ttk.Label(self.history,text='Cari nama customer, nomor, atau usaha.').pack(anchor='w',pady=(0,8)); self.search_var=tk.StringVar(); ttk.Entry(self.history,textvariable=self.search_var).pack(fill='x',pady=(0,10)); self.history_exact=None; self.search_var.trace_add('write',self.search_changed); self.hist=ttk.Treeview(self.history,columns=('date','number','business','customer','total'),show='headings');
  for k,l,w in [('date','Tanggal',110),('number','Nomor',150),('business','Usaha',250),('customer','Pelanggan',250),('total','Total',140)]: self.hist.heading(k,text=l); self.hist.column(k,width=w)
  self.hist.pack(fill='both',expand=True); self.hist.bind('<Double-1>',lambda e:self.open_invoice()); b=ttk.Frame(self.history); b.pack(fill='x',pady=12); ttk.Button(b,text='Buka invoice',command=self.open_invoice).pack(side='left'); ttk.Button(b,text='Gandakan',command=lambda:self.open_invoice(True)).pack(side='left',padx=6); ttk.Button(b,text='Hapus invoice',command=self.delete).pack(side='left'); self.refresh_history()
 def search_changed(self,*_):
  self.history_exact=None; self.refresh_history()
 def build_customers(self):
  ttk.Label(self.customers_tab,text='Customer',style='Title.TLabel').pack(anchor='w'); ttk.Label(self.customers_tab,text='Pilih customer untuk melihat riwayat invoice. Nama dan alamat tersimpan saat invoice disimpan.',style='Muted.TLabel').pack(anchor='w',pady=(0,12)); self.customer_table=ttk.Treeview(self.customers_tab,columns=('name','address','count','last'),show='headings')
  for k,label,width in [('name','Nama customer',250),('address','Alamat',400),('count','Jumlah invoice',130),('last','Invoice terakhir',130)]: self.customer_table.heading(k,text=label); self.customer_table.column(k,width=width)
  self.customer_table.pack(fill='both',expand=True); self.customer_table.bind('<Double-1>',lambda e:self.customer_history()); ttk.Button(self.customers_tab,text='Lihat riwayat invoice',command=self.customer_history,style='Primary.TButton').pack(anchor='w',pady=12); self.refresh_customers()
 def refresh_customers(self):
  rows=customer_rows(self.db); self.customer_combo['values']=[r['name'] for r in rows]
  self.customer_table.delete(*self.customer_table.get_children())
  for i,r in enumerate(rows): self.customer_table.insert('','end',iid=str(i),values=(r['name'],r['address'],r['count'],r['last'] or '-'))
 def customer_selected(self,event=None):
  name=self.vars['customer'].get(); row=self.db.execute('SELECT address FROM customers WHERE name=? COLLATE NOCASE',(name,)).fetchone()
  if row:self.vars['customer_address'].set(row[0])
 def customer_history(self):
  sel=self.customer_table.selection()
  if not sel: messagebox.showinfo(APP,'Pilih customer terlebih dahulu.'); return
  name=self.customer_table.item(sel[0],'values')[0]; self.search_var.set(name); self.history_exact=name; self.refresh_history(); self.tabs.select(self.history)
 def business(self,i): return json.loads(self.db.execute('SELECT data FROM businesses WHERE id=?',(i,)).fetchone()[0])
 def next_number(self,i):
  prefix=self.business(i)['prefix'] or 'INV'; today=date.today().strftime('%Y%m%d'); base=prefix+'-'+today+'-'; existing=[r[0] for r in self.db.execute('SELECT number FROM invoices WHERE number LIKE ?', (base+'%',))]; seq=max([int(x[len(base):]) for x in existing if x[len(base):].isdigit()] or [0])+1; return base+str(seq).zfill(3)
 def new(self):
  self.current_id=None; self.snapshot=None; self.items=[]; self.biz.set(NAMES[0]);
  for k,v in dict(number=self.next_number(0),date=date.today().isoformat(),terms='C.O.D',customer='',customer_address='',notes='',shipping_via='',discount='0',freight='0',tax='0').items(): self.vars[k].set(v)
  self.tax_entry.configure(state='disabled'); self.refresh_items(); self.tabs.select(self.editor)
 def biz_changed(self,event=None):
  self.snapshot=None; i=NAMES.index(self.biz.get()); self.tax_entry.configure(state='normal' if i==3 else 'disabled'); self.vars['tax'].set(self.business(i)['tax'] if i==3 else '0'); self.vars['number'].set(self.next_number(i)); self.refresh_total()
 def item_dialog(self,edit=False):
  sel=self.table.selection(); idx=int(sel[0]) if sel else None
  if edit and idx is None: messagebox.showinfo(APP,'Pilih barang terlebih dahulu.'); return
  win=tk.Toplevel(self); win.title('Ubah barang' if edit else 'Tambah barang'); win.transient(self); win.grab_set(); win.resizable(False,False); frame=ttk.Frame(win,padding=20); frame.pack(); values=self.items[idx] if edit else dict(name='',description='',qty='1',price='0',discount='0'); vs={}
  for row,(k,label) in enumerate([('name','Nama / kode barang'),('description','Deskripsi barang'),('qty','Jumlah'),('price','Harga satuan (Rp)'),('discount','Diskon barang (%)')]):
   ttk.Label(frame,text=label).grid(row=row,column=0,sticky='w',pady=5); v=tk.StringVar(value=values[k]); vs[k]=v; ttk.Entry(frame,textvariable=v,width=35).grid(row=row,column=1,padx=(15,0),pady=5)
  def done():
   try:
    item={k:v.get().strip() for k,v in vs.items()}; q,p,d=(dec(item[k]) for k in ('qty','price','discount'))
    if not item['name'] or q<=0 or p<0 or not 0<=d<=100: raise ValueError('Isi nama barang, jumlah lebih dari 0, harga tidak negatif, dan diskon 0–100%.')
    if edit:self.items[idx]=item
    else:self.items.append(item)
    self.refresh_items(); win.destroy()
   except ValueError as e: messagebox.showerror(APP,str(e),parent=win)
  ttk.Button(frame,text='Simpan barang',command=done,style='Primary.TButton').grid(row=5,column=1,sticky='e',pady=(14,0))
 def remove_item(self):
  sel=self.table.selection()
  if sel: self.items.pop(int(sel[0])); self.refresh_items()
 def refresh_items(self):
  self.table.delete(*self.table.get_children())
  for i,x in enumerate(self.items): self.table.insert('', 'end',iid=str(i),values=(x['name'],x['description'],x['qty'],money(dec(x['price'])),x['discount'],money(dec(x['qty'])*dec(x['price'])*(1-dec(x['discount'])/100))))
  self.refresh_total()
 def data(self,validate=True):
  i=NAMES.index(self.biz.get()); d={k:v.get().strip() for k,v in self.vars.items()}; d.update(business_id=i,business=self.business(i),items=self.items.copy())
  if validate:
   if not d['number'] or not d['customer'] or not self.items: raise ValueError('Isi nomor invoice, nama pelanggan, dan minimal satu barang.')
   try: date.fromisoformat(d['date'])
   except ValueError: raise ValueError('Tanggal harus dalam format YYYY-MM-DD.')
   calc(d)
  return d
 def refresh_total(self):
  try: self.total_label.configure(text=money(calc(self.data(False))[-1]))
  except (ValueError,AttributeError,KeyError): pass
 def save(self):
  try:
   d=self.data(); duplicate=duplicate_for_business(self.db,d['number'],d['business_id'],self.current_id)
   if duplicate: raise ValueError('Nomor invoice sudah digunakan oleh usaha ini. Gunakan nomor lain.')
   vals=(d['number'],d['customer'],d['date'],d['business']['name'],json.dumps(invoice_for_storage(d),ensure_ascii=False))
   if self.current_id: self.db.execute('UPDATE invoices SET number=?,customer=?,date=?,business=?,data=? WHERE id=?',vals+(self.current_id,))
   else: self.current_id=self.db.execute('INSERT INTO invoices(number,customer,date,business,data) VALUES(?,?,?,?,?)',vals).lastrowid
   remember_customer(self.db,d); self.db.commit(); self.snapshot=d['business']; self.refresh_history(); self.refresh_customers(); return True
  except (ValueError,sqlite3.Error) as e: messagebox.showerror(APP,str(e)); return False
 def export(self):
  if not self.save(): return
  path=filedialog.asksaveasfilename(title='Simpan PDF',defaultextension='.pdf',filetypes=[('PDF','*.pdf')],initialfile=self.vars['number'].get().replace('/','-')+'.pdf')
  if path:
   try:
    d=self.data(); create_pdf(d,path,{'9,5 × 5,5 inci':'half','9,5 × 11 inci':'full','A4':'a4'}[self.paper.get()]); warning=npwp_warning(d); messagebox.showinfo(APP,'PDF berhasil dibuat.\n'+path+('\n\n'+warning if warning else ''))
   except Exception as e: messagebox.showerror(APP,'PDF tidak dapat dibuat: '+str(e))
 def print_invoice(self):
  try:
   d=self.data(); available=direct_print.printers()
   if not available['names']: raise ValueError('Tidak ada printer yang terpasang di Windows.')
  except Exception as e:
   messagebox.showerror(APP,str(e)); return
  win=tk.Toplevel(self); win.title('Cetak invoice'); win.transient(self); win.grab_set(); win.resizable(False,False)
  frame=ttk.Frame(win,padding=20); frame.pack(fill='both',expand=True)
  ttk.Label(frame,text='Pilih printer').pack(anchor='w')
  selected=tk.StringVar(value=available['default'] if available['default'] in available['names'] else available['names'][0])
  printer_combo=ttk.Combobox(frame,textvariable=selected,values=available['names'],state='readonly',width=45); printer_combo.pack(fill='x',pady=(5,10))
  left_mm=tk.StringVar(value='15' if 'LX310' in selected.get().upper().replace('-','').replace(' ','') else '0')
  ttk.Label(frame,text='Geser hasil cetak ke kiri (mm)').pack(anchor='w')
  ttk.Spinbox(frame,from_=0,to=30,increment=1,textvariable=left_mm,width=8).pack(anchor='w',pady=(5,10))
  printer_combo.bind('<<ComboboxSelected>>',lambda e:left_mm.set('15' if 'LX310' in selected.get().upper().replace('-','').replace(' ','') else '0'))
  ttk.Label(frame,text='Ukuran kertas: '+self.paper.get()+'\nPastikan ukuran kertas sesuai pengaturan printer.',justify='left').pack(anchor='w')
  def send():
   try:
    paper={'9,5 × 5,5 inci':'half','9,5 × 11 inci':'full','A4':'a4'}[self.paper.get()]
    direct_print.print_invoice(d,selected.get(),paper,create_pdf,left_mm.get())
    win.destroy(); messagebox.showinfo(APP,'Invoice dikirim ke antrean printer.\n'+npwp_warning(d))
   except Exception as e: messagebox.showerror(APP,str(e),parent=win)
  ttk.Button(frame,text='Cetak',command=send,style='Primary.TButton').pack(anchor='e',pady=(15,0))
 def preview(self):
  try:
   d=self.data(); path=os.path.join(tempfile.gettempdir(),'nota-usaha-preview.pdf'); create_pdf(d,path,{'9,5 × 5,5 inci':'half','9,5 × 11 inci':'full','A4':'a4'}[self.paper.get()]); warning=npwp_warning(d);
   if warning: messagebox.showwarning(APP,warning)
   os.startfile(path)
  except Exception as e: messagebox.showerror(APP,str(e))
 def refresh_history(self):
  self.hist.delete(*self.hist.get_children())
  for id,num,cust,dt,biz,raw in self.db.execute('SELECT id,number,customer,date,business,data FROM invoices ORDER BY id DESC'):
   try: biz=self.business(json.loads(raw)['business_id'])['name']
   except (KeyError,ValueError,TypeError): pass
   if getattr(self,'history_exact',None) and str(cust).casefold()!=self.history_exact.casefold(): continue
   if hasattr(self,'search_var') and self.search_var.get().strip().casefold() not in (str(num)+' '+str(cust)+' '+str(biz)).casefold(): continue
   try: total=money(calc(json.loads(raw))[-1])
   except Exception: total='-'
   self.hist.insert('','end',iid=str(id),values=(dt,num,biz,cust,total))
 def open_invoice(self,duplicate=False):
  sel=self.hist.selection()
  if not sel: messagebox.showinfo(APP,'Pilih invoice terlebih dahulu.'); return
  id=int(sel[0]); d=json.loads(self.db.execute('SELECT data FROM invoices WHERE id=?',(id,)).fetchone()[0]); self.current_id=None if duplicate else id; self.snapshot=None if duplicate else d['business']; self.biz.set(NAMES[d['business_id']]); self.tax_entry.configure(state='normal' if d['business_id']==3 else 'disabled'); self.items=d['items'];
  for k in self.vars: self.vars[k].set(d.get(k,''))
  if duplicate: self.vars['number'].set(self.next_number(d['business_id'])); self.vars['date'].set(date.today().isoformat())
  self.refresh_items(); self.tabs.select(self.editor)
 def delete(self):
  sel=self.hist.selection()
  if sel and messagebox.askyesno(APP,'Hapus invoice yang dipilih? Tindakan ini tidak dapat dibatalkan.'):
   self.db.execute('DELETE FROM invoices WHERE id=?',(int(sel[0]),)); self.db.commit(); self.refresh_history(); self.refresh_customers()
 def settings(self):
  w=tk.Toplevel(self); w.title('Pengaturan usaha'); w.transient(self); w.geometry('700x700'); frame=ttk.Frame(w,padding=24); frame.pack(fill='both',expand=True)
  ttk.Label(frame,text='Pengaturan usaha',style='Title.TLabel').pack(anchor='w'); ttk.Label(frame,text='Atur identitas, rekening, dan logo untuk setiap usaha.',style='Muted.TLabel').pack(anchor='w',pady=(0,12))
  choice=tk.StringVar(value=NAMES[0]); cb=ttk.Combobox(frame,textvariable=choice,values=NAMES,state='readonly'); cb.pack(fill='x'); vs={}; fields=ttk.Frame(frame); fields.pack(fill='x',pady=(8,0)); fields.columnconfigure(0,weight=1); fields.columnconfigure(1,weight=1)
  labels=[('name','Nama usaha'),('address','Alamat'),('npwp','NPWP (jika ada)'),('bank','Nama bank / cabang'),('account','Nomor rekening'),('holder','Nama penerima rekening'),('prefix','Awalan nomor invoice'),('tax','PPN default (%) - hanya PT')]
  for i,(k,label) in enumerate(labels):
   f=ttk.Frame(fields); f.grid(row=i//2,column=i%2,sticky='ew',padx=(0,12),pady=(5,0)); ttk.Label(f,text=label).pack(anchor='w'); v=tk.StringVar(); vs[k]=v; ttk.Entry(f,textvariable=v).pack(fill='x',pady=(3,0))
  logo_data={'value':''}; logo_box=ttk.Frame(frame); logo_box.pack(fill='x',pady=(16,0)); ttk.Label(logo_box,text='LOGO USAHA',style='Eyebrow.TLabel').pack(anchor='w'); logo_label=ttk.Label(logo_box,text='Belum ada logo',style='Muted.TLabel'); logo_label.pack(anchor='w',pady=(4,8)); logo_buttons=ttk.Frame(logo_box); logo_buttons.pack(anchor='w')
  def choose_logo():
   path=filedialog.askopenfilename(parent=w,title='Pilih logo usaha',filetypes=[('Gambar','*.png *.jpg *.jpeg'),('Semua file','*.*')])
   if not path: return
   try:
    with PILImage.open(path) as image:
     image=ImageOps.exif_transpose(image); image.thumbnail((1200,1200)); image=image.convert('RGBA' if 'A' in image.getbands() else 'RGB'); buffer=io.BytesIO(); image.save(buffer,format='PNG',optimize=True); logo_data['value']=base64.b64encode(buffer.getvalue()).decode('ascii')
    logo_label.configure(text='Logo dipilih: '+os.path.basename(path)+' - simpan pengaturan untuk menerapkan')
   except Exception as e: messagebox.showerror(APP,'Logo tidak dapat dibaca: '+str(e),parent=w)
  def remove_logo():
   logo_data['value']=''; logo_label.configure(text='Logo dihapus - simpan pengaturan untuk menerapkan')
  ttk.Button(logo_buttons,text='Pilih logo PNG / JPG',command=choose_logo).pack(side='left'); ttk.Button(logo_buttons,text='Hapus logo',command=remove_logo).pack(side='left',padx=8)
  def load(*_):
   b=self.business(NAMES.index(choice.get()))
   for k,v in vs.items():v.set(b.get(k,''))
   logo_data['value']=b.get('logo',''); logo_label.configure(text='Logo sudah tersimpan' if logo_data['value'] else 'Belum ada logo')
  def save_settings():
   try:
    i=NAMES.index(choice.get()); b=self.business(i); b.update({k:v.get().strip() for k,v in vs.items()}); b['logo']=logo_data['value']
    if not b['name']: raise ValueError('Nama usaha wajib diisi.')
    if not 0<=dec(b['tax'])<=100: raise ValueError('PPN harus antara 0 dan 100%.')
    self.db.execute('UPDATE businesses SET data=? WHERE id=?',(json.dumps(b,ensure_ascii=False),i)); self.db.commit(); messagebox.showinfo(APP,'Pengaturan tersimpan.',parent=w)
   except ValueError as e: messagebox.showerror(APP,str(e),parent=w)
  cb.bind('<<ComboboxSelected>>',load); load(); ttk.Button(frame,text='Simpan pengaturan',style='Primary.TButton',command=save_settings).pack(anchor='e',pady=18)
 def backup(self):
  path=filedialog.asksaveasfilename(defaultextension='.sqlite3',initialfile='cadangan-nota-'+date.today().isoformat()+'.sqlite3',filetypes=[('Cadangan database','*.sqlite3')])
  if path:
   try:
    target=sqlite3.connect(path); self.db.backup(target); target.close(); messagebox.showinfo(APP,'Cadangan berhasil disimpan.')
   except Exception as e: messagebox.showerror(APP,str(e))
 def restore(self):
  path=filedialog.askopenfilename(filetypes=[('Cadangan database','*.sqlite3')])
  if not path:return
  if not messagebox.askyesno(APP,'Pulihkan cadangan? Semua data saat ini akan diganti. Buat cadangan data saat ini terlebih dahulu.'):return
  try:
   src=sqlite3.connect('file:'+path.replace('\\','/')+'?mode=ro',uri=True); names={r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
   if not {'businesses','invoices'}<=names or src.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise ValueError('File cadangan tidak valid.')
   src.backup(self.db); src.close(); self.db.close(); self.db=connect(); self.refresh_history(); self.refresh_customers(); self.new(); messagebox.showinfo(APP,'Data berhasil dipulihkan.')
  except Exception as e: messagebox.showerror(APP,str(e))
if __name__=='__main__': App().mainloop()
