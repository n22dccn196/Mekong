import csv,hashlib,json,math,struct,zipfile
from datetime import datetime,timezone
from pathlib import Path
R=Path(__file__).resolve().parents[1]
S=R/'artifacts/mrc/portfolio_demo/basemap_sources/natural-earth-10m-2026-11-23'
O=R/'mekong_mlops/web/preview/station-basemap.svg'
M=O.with_name('station-basemap-manifest.json')
with (R/'reports/HYDRAULIC_DOMAIN_AND_INPUT_GAP_MATRIX_2026-11-23.csv').open(encoding='utf-8-sig',newline='') as f:
 P=[(float(a['longitude']),float(a['latitude'])) for a in csv.DictReader(f)]
p=.65;B=(min(x for x,y in P)-p,min(y for x,y in P)-p,max(x for x,y in P)+p,max(y for x,y in P)+p)
BOX=(150.,22.,320.,468.)
def sha(p):
 h=hashlib.sha256()
 with p.open('rb') as f:
  for b in iter(lambda:f.read(1<<20),b''):h.update(b)
 return h.hexdigest()
def proj(x,y):
 w,s,e,n=B;u,v,ww,hh=BOX;y=max(-85,min(85,y));m=lambda a:math.log(math.tan(math.pi/4+math.radians(a)/2))
 return u+(x-w)/(e-w)*ww,v+(m(n)-m(y))/(m(n)-m(s))*hh
def hit(q):
 x,y,X,Y=q;w,s,e,n=B
 return X>=w and x<=e and Y>=s and y<=n
def simplify(a,tol=.65):
 if len(a)<3:return a
 keep={0,len(a)-1};stack=[(0,len(a)-1)];t2=tol*tol
 while stack:
  i,j=stack.pop();x,y=a[i];X,Y=a[j];dx=X-x;dy=Y-y;ll=dx*dx+dy*dy;best=t2;k=None
  for z in range(i+1,j):
   u,v=a[z];t=0 if not ll else max(0,min(1,((u-x)*dx+(v-y)*dy)/ll));d=(u-x-t*dx)**2+(v-y-t*dy)**2
   if d>best:best,k=d,z
  if k is not None:keep.add(k);stack.extend(((i,k),(k,j)))
 return [a[i] for i in sorted(keep)]
def shapes(path,typ):
 with zipfile.ZipFile(path) as z:
  bad=z.testzip()
  if bad:raise RuntimeError('zip error '+bad)
  data=z.read(next(n for n in z.namelist() if n.lower().endswith('.shp')))
 off=100
 while off+8<=len(data):
  _,words=struct.unpack_from('>ii',data,off);off+=8;r=data[off:off+words*2];off+=words*2
  if len(r)<44 or struct.unpack_from('<i',r,0)[0]!=typ or not hit(struct.unpack_from('<4d',r,4)):continue
  np,nv=struct.unpack_from('<2i',r,36)
  if np<1 or nv<2:continue
  starts=struct.unpack_from(f'<{np}i',r,44);pos=44+np*4;pts=list(struct.iter_unpack('<2d',r[pos:pos+16*nv]));parts=[]
  for k,start in enumerate(starts):
   end=starts[k+1] if k+1<np else nv;q=pts[start:end]
   if len(q)>1 and hit((min(x for x,y in q),min(y for x,y in q),max(x for x,y in q),max(y for x,y in q))):parts.append(q)
  if parts:yield parts
def render(path,typ,cls,fill,stroke,width,closed):
 out=[];count=0
 for parts in shapes(path,typ):
  ds=[]
  for part in parts:
   a=simplify([proj(x,y) for x,y in part])
   if len(a)>1:ds.append('M %.1f %.1f '%a[0]+' '.join('L %.1f %.1f'%q for q in a[1:])+(' Z' if closed else ''))
  if ds:out.append(f'<path class="{cls}" d="{" ".join(ds)}" fill="{fill}" stroke="{stroke}" stroke-width="{width}" fill-rule="evenodd"/>');count+=1
 return '\n'.join(out),count
countries=S/'ne_10m_admin_0_countries.zip';rivers=S/'ne_10m_rivers_lake_centerlines.zip'
c,nc=render(countries,5,'country','#dce9df','#8aa49a',.7,True)
r,nr=render(rivers,3,'river','none','#72a8b9',1,False)
x,y,w,h=BOX
svg=f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 620 520" role="img" aria-labelledby="title desc"><title id="title">Mekong Signals generalized station locator context</title><desc id="desc">Natural Earth country outlines and generalized river centerlines. Locator context only; not station topology, surveyed channel geometry, flood extent, or modeled depth.</desc><defs><clipPath id="extent"><rect x="{x}" y="{y}" width="{w}" height="{h}"/></clipPath></defs><rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#eff6f3" stroke="#a5bcb3"/><g clip-path="url(#extent)">{c}{r}</g><text x="{x+4}" y="{y+h-6}" fill="#546e67" font-size="9">Natural Earth generalized locator context - not a flood map</text></svg>'''
O.parent.mkdir(parents=True,exist_ok=True);O.write_text(svg,encoding='utf-8',newline='\n')
D={'asset':O.name,'generated_at_utc':datetime.now(timezone.utc).isoformat().replace('+00:00','Z'),'terms_url':'https://www.naturalearthdata.com/about/terms-of-use/','extent_wgs84':{'west':B[0],'south':B[1],'east':B[2],'north':B[3]},'projection':'Web Mercator y / longitude x; locator context only','not_for':['station-to-reach topology','surveyed cross-sections','observed flood extent','hydraulic modeled depth'],'sources':[{'file':countries.name,'version':'Natural Earth 10m cultural vectors v5.1.1','url':'https://www.naturalearthdata.com/downloads/10m-cultural-vectors/','sha256':sha(countries)},{'file':rivers.name,'version':'Natural Earth 10m physical vectors v5.0.0','url':'https://www.naturalearthdata.com/downloads/10m-physical-vectors/','sha256':sha(rivers)}],'country_features':nc,'river_features':nr,'asset_bytes':O.stat().st_size,'asset_sha256':sha(O)}
M.write_text(json.dumps(D,indent=2)+'\n',encoding='utf-8',newline='\n');print(json.dumps(D,indent=2))
