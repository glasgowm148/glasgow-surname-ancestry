// clusteredFallbackRendering: keep summaries at geography, never stack callouts.
function drawTiles(){
 if(!road.checked)return;
 const z=Math.floor(camera.z),size=256*2**(camera.z-z),n=2**z;
 const originX=width/2-camera.x*n*size,originY=height/2-camera.y*n*size;
 const minX=Math.max(0,Math.floor(-originX/size)),maxX=Math.min(n-1,Math.floor((width-originX)/size));
 const minY=Math.max(0,Math.floor(-originY/size)),maxY=Math.min(n-1,Math.floor((height-originY)/size));
 const now=performance.now();
 let unavailable=false;
 for(let x=minX;x<=maxX;x++)for(let y=minY;y<=maxY;y++){
  const key=z+'/'+x+'/'+y;
  let tile=tiles.get(key);
  // Retry only on a later redraw of this area. No timer or background requests.
  if(!tile||(tile.retryAt&&now>=tile.retryAt)){
   const image=new Image();
   tile={image,retryAt:0,failed:!!tile};
   image.referrerPolicy='strict-origin-when-cross-origin';
   image.onload=()=>{tile.failed=false;queue()};
   image.onerror=()=>{tile.failed=true;tile.retryAt=performance.now()+30000;queue()};
   tiles.set(key,tile);
   if(tiles.size>240)tiles.delete(tiles.keys().next().value);
   image.src='https://tile.openstreetmap.org/'+key+'.png';
  }
  if(tile.failed)unavailable=true;
  const image=tile.image;
  if(image.complete&&image.naturalWidth)ctx.drawImage(image,originX+x*size,originY+y*size,size+.5,size+.5);
 }
 const status=$('#r-tile-status');
 const message=unavailable?'Some street tiles are unavailable. The local map and research points are still visible.':
  'Street tiles are requested from OpenStreetMap. Research markers still use supplied coordinates.';
 if(status.textContent!==message)status.textContent=message;
}
function describeMapCluster(g){
 const local=g.rows.filter(p=>!p.broad).reduce((n,p)=>n+p.visible.length,0);
 const state=g.rows.filter(p=>p.stateFallback).reduce((n,p)=>n+p.visible.length,0);
 const country=g.count-local-state;
 const name=g.rows.length===1?g.rows[0].name:g.rows.length+' representative locations';
 const precision=[local?local.toLocaleString()+' local':null,state?state.toLocaleString()+' approximate state-level':null,country?country.toLocaleString()+' country-level':null].filter(Boolean).join(', ');
 return name+' / '+precision+' associations'+(g.rows.length>1?'. Click to zoom in.':'');
}
function fitMapLabel(text,limit){
 if(ctx.measureText(text).width<=limit)return text;
 const chars=Array.from(text);
 let low=0,high=chars.length;
 while(low<high){
  const mid=Math.ceil((low+high)/2);
  if(ctx.measureText(chars.slice(0,mid).join('')+'...').width<=limit)low=mid;
  else high=mid-1;
 }
 return chars.slice(0,low).join('')+'...';
}
// Filtering replaces the array. Panning and zooming mutate the camera in place.
let lastLayout;
function mapLayout(){
 const {x,y,z}=camera;
 if(lastLayout&&lastLayout.points===filtered&&lastLayout.width===width&&lastLayout.height===height&&
    lastLayout.x===x&&lastLayout.y===y&&lastLayout.z===z)return lastLayout;
 const grid=new Map(),cell=camera.z>10?24:43;
 const radius=count=>Math.min(25,7+Math.log2(count+1)*2.1);
 for(const p of filtered){
  const s=project(p);
  if(s.x<-30||s.y<-30||s.x>width+30||s.y>height+30)continue;
  // State, country and local points all participate in spatial clustering.
  const key=Math.floor(s.x/cell)+':'+Math.floor(s.y/cell);
  let g=grid.get(key);
  if(!g){g={x:0,y:0,rows:[],count:0};grid.set(key,g)}
  g.x+=s.x;g.y+=s.y;g.rows.push(p);g.count+=p.visible.length;
 }
 const clusters=[...grid.values()];
 for(const g of clusters){g.x/=g.rows.length;g.y/=g.rows.length;g.r=radius(g.count)}
 // Merge overlapping circles, rather than displacing any marker. Each pass
 // removes a cluster or stops, so even dense views have a bounded layout.
 let changed=true;
 while(changed){
  changed=false;
  for(let i=0;i<clusters.length;i++)for(let j=clusters.length-1;j>i;j--){
   const a=clusters[i],b=clusters[j];
   if(Math.hypot(a.x-b.x,a.y-b.y)>=a.r+b.r+9)continue;
   const n=a.rows.length,m=b.rows.length;
   a.x=(a.x*n+b.x*m)/(n+m);a.y=(a.y*n+b.y*m)/(n+m);
   a.rows.push(...b.rows);a.count+=b.count;a.r=radius(a.count);
   clusters.splice(j,1);changed=true;
  }
 }
 for(const g of clusters){
  g.broad=g.rows.every(p=>p.broad);
  g.hasFallback=g.rows.some(p=>p.broad);
  const counts=new Map();
  for(const p of g.rows)counts.set(p.country,(counts.get(p.country)||0)+p.visible.length);
  g.country=counts.size===1?g.rows[0].country:'other';
  if(!g.broad&&counts.size>1)g.slices=counts;
 }
 // Labels may be omitted in a dense view; records and counts never are.
 // Keep each label inside the canvas and clear of every marker and label.
 ctx.font='11px sans-serif';
 const placed=[],labelLimit=width<600?8:16;
 for(const g of [...clusters].sort((a,b)=>b.count-a.count)){
  if(placed.length>=labelLimit)break;
  if(!g.hasFallback&&camera.z<7)continue;
  let text;
  if(g.rows.length===1){
   const p=g.rows[0];text=p.broad&&!p.stateFallback?(R.palette[p.country]?.label||'Country summary'):p.name.split(' \u00b7 ')[0];
  }else text=g.country==='other'?g.rows.length+' locations':R.palette[g.country]?.label||g.rows.length+' locations';
  const maxLabelWidth=Math.min(150,width-24);
  text=fitMapLabel(text,maxLabelWidth);
  const w=ctx.measureText(text).width+12,h=20;
  const x=g.x-w/2,y=g.y+g.r+7;
  if(x<6||x+w>width-6||y<6||y+h>height-6)continue;
  if(placed.some(b=>x<b.x+b.w+4&&x+w+4>b.x&&y<b.y+b.h+4&&y+h+4>b.y))continue;
  if(clusters.some(b=>{const dx=b.x-Math.max(x,Math.min(b.x,x+w)),dy=b.y-Math.max(y,Math.min(b.y,y+h));return dx*dx+dy*dy<(b.r+5)**2}))continue;
  placed.push({x,y,w,h,text});
 }
 const total=clusters.reduce((n,g)=>n+g.count,0);
 $('#r-map-view-count').textContent=total.toLocaleString()+' associations in view (including fallback summaries)';
 lastLayout={points:filtered,width,height,x,y,z,clusters,placed};
 return lastLayout;
}
function draw(){
 if(!width||!height)return;
 ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,width,height);
 ctx.fillStyle='#eff3ed';ctx.fillRect(0,0,width,height);drawLand();drawTiles();
 const layout=mapLayout();
 clusters=layout.clusters;
 for(const g of clusters){
  ctx.fillStyle=g.broad?'#faf4e5':R.palette[g.country]?.color||'#777c76';
  ctx.beginPath();ctx.arc(g.x,g.y,g.r,0,Math.PI*2);ctx.fill();
  if(g.slices){
   let angle=-Math.PI/2;
   for(const [key,n] of g.slices){
    const next=angle+2*Math.PI*n/g.count;
    ctx.fillStyle=R.palette[key]?.color||'#777c76';ctx.beginPath();
    ctx.moveTo(g.x,g.y);ctx.arc(g.x,g.y,g.r,angle,next);ctx.closePath();ctx.fill();angle=next;
   }
  }
  ctx.beginPath();ctx.arc(g.x,g.y,g.r,0,Math.PI*2);
  ctx.strokeStyle=g.broad?'#796446':'#fffffa';ctx.lineWidth=1.8;
  ctx.setLineDash(g.broad?[3,3]:[]);ctx.stroke();ctx.setLineDash([]);
  if(g.hasFallback&&!g.broad){
   ctx.beginPath();ctx.arc(g.x,g.y,g.r+3,0,Math.PI*2);
   ctx.strokeStyle='#796446';ctx.lineWidth=1.5;ctx.setLineDash([3,3]);ctx.stroke();ctx.setLineDash([]);
  }
  if(g.count>1||g.broad){
   ctx.font='600 '+(g.count>999?10:11)+'px sans-serif';ctx.fillStyle=g.broad?'#59482e':'#fffdf4';
   ctx.textAlign='center';ctx.textBaseline='middle';ctx.fillText(g.count.toLocaleString(),g.x,g.y+.5);
  }
  if(selected&&g.rows.some(p=>p.key===selected)){
   ctx.beginPath();ctx.arc(g.x,g.y,g.r+6,0,Math.PI*2);
   ctx.strokeStyle='#243f31';ctx.lineWidth=2;ctx.stroke();
  }
 }
 ctx.font='11px sans-serif';ctx.textAlign='center';ctx.textBaseline='middle';
 for(const {x,y,w,h,text} of layout.placed){
  ctx.fillStyle='#f7f9f2ee';ctx.beginPath();ctx.roundRect(x,y,w,h,4);ctx.fill();
  ctx.fillStyle='#3d5837';ctx.fillText(text,x+w/2,y+h/2);
 }
}
