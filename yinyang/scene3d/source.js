import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { createElement, RotateCcw } from 'lucide';

const view = document.getElementById('view');
document.getElementById('reset').append(createElement(RotateCcw));
let state = { phase: 'unassigned', modules: [] }, bridge = null, frame = 0, dirty = true, focus = 'overview';
const scene = new THREE.Scene();
scene.background = new THREE.Color('#eff4f2');
const camera = new THREE.OrthographicCamera(-19, 19, 19, -19, .1, 150);
const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.outputColorSpace = THREE.SRGBColorSpace;
view.append(renderer.domElement);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.minZoom = .7;
controls.maxZoom = 3;
controls.maxPolarAngle = Math.PI / 2.1;
controls.addEventListener('change', () => { dirty = true; });
scene.add(new THREE.HemisphereLight(0xffffff, 0xb2c3bb, 2.1));
const light = new THREE.DirectionalLight(0xffffff, 2);
light.position.set(5, 30, 15);
scene.add(light);
let content = new THREE.Group(), wasActive = false;
let target = content, planes = [], anchors = [], pickable = [];
scene.add(content);
function label(text, width, size = 28, color = '#233a34') {
  const canvas = document.createElement('canvas'); canvas.width = 1024; canvas.height = 256;
  const ctx = canvas.getContext('2d'); ctx.clearRect(0,0,1024,256);
  ctx.fillStyle = color; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  ctx.font = `600 ${size}px "PingFang SC", sans-serif`; ctx.fillText(text, 512, 128, 1000);
  const texture = new THREE.CanvasTexture(canvas); texture.colorSpace = THREE.SRGBColorSpace;
  const mesh = new THREE.Mesh(new THREE.PlaneGeometry(width, Math.min(.9, Math.max(.5, width / 8))), new THREE.MeshBasicMaterial({ map:texture, transparent:true, depthWrite:false, side:THREE.DoubleSide }));
  mesh.rotation.x = -Math.PI / 2;
  return mesh;
}
function box(x,z,w,d,color,y=.12,height=.18) {
  const geometry = new THREE.BoxGeometry(w,height,d);
  const mesh = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({color, roughness:.85}));
  mesh.position.set(x,y,z); target.add(mesh);
  const outline = new THREE.LineSegments(new THREE.EdgesGeometry(geometry), new THREE.LineBasicMaterial({color:'#a7b6b4'}));
  outline.position.copy(mesh.position);target.add(outline);return mesh;
}
function addLabel(text,x,z,w,y=.3,size=44,color='#233a34') {
  const mesh=label(text,w,size,color); mesh.position.set(x,y,z); target.add(mesh);
}
function rebuild() {
  content.traverse(o => { o.geometry?.dispose(); if(o.material){o.material.map?.dispose();o.material.dispose();} });
  scene.remove(content); content = new THREE.Group(); scene.add(content);
  target = content; planes = []; anchors = []; pickable = [];
  document.getElementById('labels').replaceChildren();
  const active = ['partial','complete'].includes(state.phase);
  const empty=document.getElementById('empty');empty.hidden=active;empty.textContent=state.phase==='unassigned'?'待分类':'待拆分';
  for (const id of ['yang','yin']) document.getElementById(id).disabled = !active;
  if (!active) {
    wasActive = false;
    focus = 'overview'; updateMode();
    box(0,0,22,9,'#e3ebe7',0,.16);
    reset(); dirty = true;
    return;
  }
  for (const [index,plane] of ['阳盘','阴盘'].entries()) {
    target = new THREE.Group(); planes.push(target); content.add(target);
    const cx = index ? 9 : -9;
    box(cx,0,16,14, active ? (index ? '#dcebe5' : '#f3e4e5') : '#e5ebe8', 0,.25);
    {
      const node=document.createElement('div');node.className='plane-title';node.style.color=index?'#22695a':'#a64152';
      const name=document.createElement('span');name.textContent=plane;
      const number=document.createElement('span');number.hidden=true;node.append(name,number);
      document.getElementById('labels').append(node);
      anchors.push({node,name,number,fullName:plane,overviewName:plane,x:cx,z:-7.2,w:8,d:1,plane:index,isPhase:true});
    }
    const phases = state.phases?.length ? state.phases : ['过去','现在'];
    const phaseWidth = 14.8 / phases.length;
    for(const [phaseIndex,phase] of phases.entries()){
      const offset = -7.4 + phaseWidth * (phaseIndex + .5);
      const node=document.createElement('div');node.className='phase-label';
      const name=document.createElement('span');name.textContent=phase;
      const number=document.createElement('span');number.hidden=true;node.append(name,number);
      document.getElementById('labels').append(node);
      anchors.push({node,name,number,fullName:phase,overviewName:phase,x:cx+offset,z:-5.8,w:phaseWidth-.3,d:1,plane:index,isPhase:true});
    }
    const phaseCells = phases.length * 4;
    for (let i=0; i<state.modules.length; i++) {
      const m=state.modules[i]; if(!m) continue;
      let x,z,w,d;
      if(i<phaseCells){
        const offset = -7.4 + phaseWidth * (Math.floor(i / 4) + .5), zone=i%4;
        x=cx+offset+(zone===1?-phaseWidth/4:zone===3?phaseWidth/4:0);
        z=zone===0?-4.5:zone===2?-1.3:-2.9;
        w=zone===1||zone===3?phaseWidth/2-.25:phaseWidth-.4; d=1.4;
      } else {x=cx;z=.55+(i-phaseCells)*1.4;w=14.5;d=1.15;}
      const count=index ? m.yin : m.yang;
      const colors = ['#cee5d9','#d4e4f1','#f1e1bd','#ebd5de'];
      const fill = state.mode === 'emergence'
        ? new THREE.Color(count ? '#f9dce0' : '#f2f5f3').lerp(new THREE.Color('#b12d44'), Math.min(Math.max(count-1,0)/7,1))
        : i<phaseCells ? colors[i%4] : ['#e5e4c9','#dfebe4','#d9e6ed','#dfebe4'][i-phaseCells];
      const selected = state.selectedScope === plane+'|'+m.id;
      const tile=box(x,z,w,d,selected ? '#f2cf58' : fill,.23,.18);
      tile.userData.baseColor = new THREE.Color(fill);
      if(state.mode === 'emergence'){tile.userData.scope=plane+'|'+m.id;pickable.push(tile);}
      const shortName=i<phaseCells ? m.name.split(' · ').at(-1).replace('设备工艺','工艺') : m.name;
      const node=document.createElement('div');node.className='tile-label'+(i>=phaseCells?' band':'');
      if(state.mode==='emergence'&&count>=5&&!selected){node.style.color='#ffffff';node.style.textShadow='none';}
      node.dataset.scope=plane+'|'+m.id;
      node.dataset.dark=String(count>=5);
      const name=document.createElement('span');name.textContent=shortName;
      const number=document.createElement('span');number.textContent=state.mode === 'emergence' ? String(count) : `${count}只${m.pending ? ' · 待'+m.pending : ''}`;
      node.append(name);if(i<phaseCells)node.append(document.createElement('br'));node.append(number);
      document.getElementById('labels').append(node);
      anchors.push({node,name,number,fullName:shortName,overviewName:shortName,x,z,w,d,plane:index});
    }
  }
  target = content;
  applyFocus(!wasActive);
  wasActive = true;
  dirty = true;
}
function updateMode(){for(const id of ['overview','yang','yin'])document.getElementById(id).setAttribute('aria-pressed',String(focus===id));}
function reset(){const x=focus==='yang'?-9:focus==='yin'?9:0;camera.position.set(x+10,42,28);controls.target.set(x,0,0);camera.zoom=focus==='overview'?1:1.9;camera.updateProjectionMatrix();controls.update();dirty=true;}
function applyFocus(recenter=true){planes.forEach((group,index)=>{group.visible=focus==='overview'||(focus==='yang'&&index===0)||(focus==='yin'&&index===1)});updateMode();if(recenter)reset();else dirty=true;}
function updateLabels(){
  const width=view.clientWidth,height=view.clientHeight;
  const project=(x,z)=>new THREE.Vector3(x,.36,z).project(camera);
  for(const a of anchors){
    const visible=focus==='overview'||(focus==='yang'&&a.plane===0)||(focus==='yin'&&a.plane===1);
    a.node.hidden=!visible;
    if(!visible)continue;
    if(state.mode==='emergence'&&focus==='overview'&&a.isPhase&&!a.node.classList.contains('plane-title')){a.node.hidden=true;continue;}
    a.name.textContent=focus==='overview'?a.overviewName:a.fullName;
    a.name.hidden=state.mode==='emergence'&&focus==='overview'&&!a.isPhase;
    a.number.hidden=a.isPhase||(focus==='overview'&&state.mode!=='emergence');
    const br=a.node.querySelector('br');if(br)br.hidden=focus==='overview';
    const p=project(a.x,a.z),l=project(a.x-a.w*.43,a.z),r=project(a.x+a.w*.43,a.z);
    const w=Math.abs(r.x-l.x)*width/2;
    a.node.style.left=`${(p.x+1)*width/2}px`;a.node.style.top=`${(1-p.y)*height/2}px`;
    a.node.style.width='max-content';a.node.style.maxWidth=`${Math.max(0,w)}px`;
    if(w<(state.mode==='emergence'&&!a.isPhase?8:25)||p.x < -1||p.x > 1||p.y < -1||p.y > 1)a.node.hidden=true;
  }
}
function resize(){const w=Math.max(view.clientWidth,1),h=Math.max(view.clientHeight,1),a=w/h;const span=Math.max(31,39/a);camera.left=-span*a/2;camera.right=span*a/2;camera.top=span/2;camera.bottom=-span/2;camera.updateProjectionMatrix();renderer.setSize(w,h,false);dirty=true;}
window.setFoundationState = value => {state=typeof value==='string'?JSON.parse(value):value;rebuild(); if(bridge)requestAnimationFrame(()=>bridge.appliedRevision(state._revision||0));};
window.setSelectedScope = scope => {
  state.selectedScope=scope;
  const next=scope?.startsWith('阳盘|')?'yang':scope?.startsWith('阴盘|')?'yin':null;
  if(next&&focus!=='overview'&&focus!==next){focus=next;applyFocus();}
  for(const tile of pickable)tile.material.color.copy(tile.userData.scope===scope ? new THREE.Color('#f2cf58') : tile.userData.baseColor);
  for(const node of document.querySelectorAll('.tile-label')){
    const dark=node.dataset.scope!==scope&&node.dataset.dark==='true';
    node.style.color=dark?'#ffffff':'#1c3831';node.style.textShadow=dark?'none':'0 1px 2px white';
  }
  dirty=true;
};
window.foundation3d = {stats:()=>({phase:state.phase,selectedScope:state.selectedScope,selectedColor:pickable.find(x=>x.userData.scope===state.selectedScope)?.material.color.getHexString(),planeCount:['partial','complete'].includes(state.phase)?2:0, moduleCounts:[state.modules.length,state.modules.length],visible:planes.map(p=>p.visible),focus,frames:frame, camera:camera.position.toArray()}),pixels:()=>{renderer.render(scene,camera);const gl=renderer.getContext(),p=new Uint8Array(gl.drawingBufferWidth*gl.drawingBufferHeight*4);gl.readPixels(0,0,gl.drawingBufferWidth,gl.drawingBufferHeight,gl.RGBA,gl.UNSIGNED_BYTE,p);let n=0;for(let i=0;i<p.length;i+=16)if(Math.abs(p[i]-239)+Math.abs(p[i+1]-244)+Math.abs(p[i+2]-242)>20)n++;return n;}, target:scope=>{const tile=pickable.find(x=>x.userData.scope===scope);if(!tile)return null;const p=tile.position.clone().project(camera),r=renderer.domElement.getBoundingClientRect();return {x:r.left+(p.x+1)*r.width/2,y:r.top+(1-p.y)*r.height/2};}};
document.getElementById('reset').addEventListener('click',reset);
for(const id of ['overview','yang','yin'])document.getElementById(id).addEventListener('click',()=>{focus=id;applyFocus();});
let press=null;
view.addEventListener('pointerdown',event=>{if(event.button===0)press={x:event.clientX,y:event.clientY};});
view.addEventListener('pointerup',event=>{
  if(!press||Math.hypot(event.clientX-press.x,event.clientY-press.y)>5){press=null;return;}
  press=null;
  const rect=renderer.domElement.getBoundingClientRect();
  const pointer=new THREE.Vector2((event.clientX-rect.left)/rect.width*2-1,-(event.clientY-rect.top)/rect.height*2+1);
  const ray=new THREE.Raycaster();ray.setFromCamera(pointer,camera);
  const hit=ray.intersectObjects(pickable.filter(tile=>tile.parent.visible),false)[0];
  if(hit&&bridge)bridge.selectScope(hit.object.userData.scope);
});
new ResizeObserver(resize).observe(view); resize(); reset(); rebuild();
function animate(){requestAnimationFrame(animate);controls.update();if(dirty){renderer.render(scene,camera);updateLabels();frame++;dirty=false;}} animate();
if(window.qt?.webChannelTransport){const script=document.createElement('script');script.src='qrc:///qtwebchannel/qwebchannel.js';script.onload=()=>new window.QWebChannel(window.qt.webChannelTransport,c=>{bridge=c.objects.foundation;bridge.stateChanged.connect(window.setFoundationState);bridge.ready();});document.head.append(script);}
