// SPDX-License-Identifier: Apache-2.0
const byId=id=>document.getElementById(id);
const set=(id,value)=>{byId(id).textContent=value};
const experiments=[
 ['Can you tell the two devices apart?',
  'An unknown device answered 84 experiments. The host compiled those observations into a new program. Send both devices the same binary commands. Five consecutive ones reveal the hidden state.'],
 ['How short a pulse can you see?',
  'The clock ticks every 25 ns. Two repeating pulses are shorter than that. Slide the phase, then lock the source to the clock to see why some pulses disappear.'],
 ['Send a message at 10 Mbit/s.',
  'Four programs turn your text into a complete Ethernet II frame. The simulated host stops writing before the first bit leaves the chip. Change the payload and inspect the resulting wire data.']
];
const worker=new Worker(URL.createObjectURL(new Blob([byId('worker').textContent],{type:'text/javascript'})));
const tabs=[...document.querySelectorAll('nav button')];
let mode=0,id=0,live=null;
const teal='#65ecc2',amber='#ffba70',blue='#95c6fc',dim='#adc6c7';
function flag(text,warn=false){
  set('state',text);
  byId('state').classList.toggle('warning',warn);
}
function metrics(list) {
  byId('stats').replaceChildren(...list.map(([name,value])=>{
    const item=document.createElement('div'), label=document.createElement('small'), number=document.createElement('b');
    item.className='metric'; label.textContent=name;number.textContent=value;
    item.append(label,number);return item;
  }));
}
function draw(channels, labels=[], fault=null, unit='ticks') {
  const offset=137,width=896;
  let svg='<svg viewBox="0 0 1060 250" role="img" aria-label="Digital waveforms from the simulated chip">';
  const text=(x,y,s,color=dim,size=13,align='start')=>{svg+='<text x="'+x+'" y="'+y+'" font-size="'+size+'" fill="'+color+'" text-anchor="'+align+'">'+s+'</text>'};
  const line=(x,y,a,b,style)=>{svg+='<path d="M'+x+' '+y+' L'+a+' '+b+'" class="'+style+'"/>'};
  const n=channels[0][1].length, pos=i=>offset+i*width/n;
  const step=[1,2,4,8,10,16,20,25,32,40,50,64,80,100,128].find(x=>n/x<=16)||128;
  for(let i=0;i<=n;i+=step){
    const x=pos(i);
    line(x,30,x,216,'tracebg');
    text(x,236,i,dim,12,'middle');
  }
  text(5,236,unit,dim,12);
  for(const {at,label} of labels){
    const x=pos(at);
    line(x,27,x,214,'hair');
    text(x+4,20,label,blue,13);
  }
  if(fault!==null) {
    const x=pos(fault);
    svg+='<rect x="'+(x-1)+'" width="'+Math.max(width/n+2,3)+'" y="29" height="186" fill="#ff8657" opacity=".4"/>';
  }
  for(const [idx,[name,values,color]] of channels.entries()){
    const stride=182/channels.length,top=36+idx*stride;
    const floor=top+stride*.61;
    text(5,top+stride*.38,name,color,14);
    line(offset,top,offset+width,top,'tracebg');line(offset,floor,offset+width,floor,'hair');
    let d='';
    for(let i=0;i<values.length;i++) {
      const x=offset+width*i/n,y=values[i]?top:floor;
      if(values[i]===null) continue;
      if(i===0 || values[i-1]===null) d+='M'+x+' '+y;
      else if(values[i-1]!==values[i])d+='H'+x+'V'+y;
      if(i===values.length-1||values[i+1]===null)d+='H'+(x+width/n);
    }
    svg+='<path class="trace" stroke="'+color+'" d="'+d+'"/>';
  }
  const view=byId('plot');
  view.innerHTML=svg+'</svg>';
  const stroke=view.querySelector('svg');
  stroke.style.minWidth=Math.max(720,labels.length*23)+'px';
  view.scrollLeft=fault===null?0:pos(fault)*stroke.clientWidth/1060-view.clientWidth/2;
}
function explain(title,description,code) {
  set('inside',title);set('method',description);set('program',code);
}
function replaceView(r) {
  const liveProbe=!!r.measurements, trigger='1'.repeat(Math.min(r.states,5));
  set('traceName','Side by side  /  25 ns per tick');
  flag(r.miss===null?'Every response matched':'First mismatch at tick '+r.miss,r.miss!==null);
  draw([['Request',r.strobe,blue],['Original',r.original,teal],['Learned',r.learned,amber]],r.labels,r.miss);
  set('caption',r.prefix?'Before tick zero, both programs matched on '+r.prefix+' consecutive ones ('+r.hidden+' clocks). The plot shows your commands.':'Each label is a command bit. Two lanes on the same simulated chip drive the response pins. Tick zero is the first request.');
  metrics([[liveProbe?'Replies measured':'Reset experiments',liveProbe?r.measurements:r.probes],['Long replies',r.delayed],['Learned states',r.states],['Program size',r.words+' / 32']]);
  const context=liveProbe?'The browser inferred a period of '+r.states+' from two runs and compiled a new program. ':'The original counts requests in a register. The replacement remembers history in its program counter. ';
  set('detail',r.miss!==null?'The highlighted tick exposes the fault. The replacement spends one extra cycle waiting before its long reply.':context+(byId('mutate').checked?'The fault is hidden. Send '+trigger+' to expose it.':'Enable the fault and send '+trigger+' to separate them.'));
  const method=liveProbe?'An external test jig observes 256 replies, then checks cancellation and two more periods. This learner assumes a counter with a reset on zero. The first run starts from reset, with no knowledge of the chosen period.':'The Python host used only pulse timing and a bound of five states. An independent binary check added one startup clock. The browser loads this compiled result and runs your inputs.';
  explain('How the replacement was built',method+' The listing shows the unmodified replacement.',r.assembly);
}
function scopeView(r) {
  const known=r.coverage===r.folded.length;
  flag(known?'All phases covered':'Aliased · no reconstruction',!known);
  set('traceName','Sampling order  /  Phase order');
  draw([['In time',r.raw,blue],['By phase',r.folded,teal]],[],null,'sample / bin');
  set('caption','Top row shows 128 consecutive samples. The lower row sorts those same samples by phase within a single period. Gaps are unobserved phases.');
  metrics([['High samples',r.raw.filter(Boolean).length+' / 128'],['Phase coverage',r.coverage+' / '+r.folded.length],['Pulse widths',known?r.widths.map(x=>+x.toFixed(2)).join(' · ')+' ns':'Unknown'],['Grid spacing',known?'1.5625 ns':'Incomplete']]);
  set('detail',known?'The source repeats every 127/16 clocks. Each rising clock edge samples a different phase. Ideal width uncertainty is one bin, ±1.5625 ns. A single isolated pulse does not provide these repeated views.':'Only eight phases are visible, even after 128 samples. The decoder refuses to guess what was missed.');
  explain('Inspect the sampled levels','The source provides only a binary level on each sampled edge. The host reads 16 data bytes from the four queues. Reordering requires a known source period. No analog bandwidth or single-shot resolution is implied.',r.raw.join('').match(/.{16}/g).join('  '));
}
function packetDownload(frame) {
  const body=frame.slice(8,-4), bytes=new Uint8Array(40+body.length);
  const view=new DataView(bytes.buffer);
  for(const [p,v] of [[0,0xa1b2c3d4],[4,0x00040002],[16,65535],[20,1],[32,body.length],[36,body.length]]) view.setUint32(p,v,true);
  bytes.set(body,40);
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([bytes],{type:'application/vnd.tcpdump.pcap'}));
  a.download='PinRelay-wire.pcap';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);
}
function etherView(r) {
  const i=+byId('etherWindow').value,hex=n=>n.toString(16).padStart(2,'0').toUpperCase();
  const slice=v=>v.slice(32*i,32*(i+4));
  set('traceName','Manchester  /  25 ns per tick');
  flag('All 72 wire bytes verified');
  const pos=slice(r.pos), neg=slice(r.neg);
  const labels=r.decoded.slice(i,i+4).map((b,j)=>({at:j*32,label:'0x'+hex(b)}));
  draw([['UIO0 +',pos,teal],['UIO1 −',neg,amber],['Decoded',pos.map((_,j)=>pos[(j&~3)+2]),blue]],labels);
  set('caption','Wire bytes '+(i+1)+'–'+(i+4)+' of 72, least significant bit first. The decoder checks all 576 bit cells and the CRC residue using only these two pins.');
  metrics([['Payload',r.bytes+' / 46 B'],['Line rate','10 Mbit/s'],['Burst','57.6 µs'],['FCS on wire',r.decoded.slice(-4).map(hex).join('')]]);
  set('detail','The host supplies the checksum. The chip streams the frame autonomously. This digital model excludes the analog line driver, transformer and cable.');
  const save=document.createElement('button');save.id='pcap';save.textContent='Save decoded PCAP ↓';
  save.onclick=()=>packetDownload(r.decoded);byId('detail').appendChild(save);
  explain('Inspect all 72 bytes','The first eight bytes contain the preamble and delimiter. The exported packet omits those and the four-byte FCS, as many network interfaces do.',r.decoded.map(hex).join(' ').match(/.{1,36}/g).join('\n'));
}
function run(){
  const counter=byId('device').value==='1';
  byId('limit').hidden=!counter;
  byId('period').disabled=!counter||mode!==0;
  byId('bits').disabled=mode!==0;
  if(mode===0) set('intro',counter?'Set the period of a simulated device. The browser must discover it from the pins. Both devices then receive enough ones to put the rare response within five more requests.':experiments[0][1]);
  const params=[[byId('bits').value.trim(),byId('mutate').checked,counter?(+byId('period').value||-1):0],
    [byId('alias').checked,+byId('phase').value],[byId('payload').value]][mode];
  byId('run').disabled=true;
  flag('Simulating the chip…');
  live=null;
  byId('pcap')?.remove();
  worker.postMessage({id:++id,mode,params});
}
function changeMode(i) {
  mode=i;
  set('title',experiments[i][0]);
  set('intro',experiments[i][1]);
  tabs.forEach((t,index)=>{
    t.setAttribute('aria-pressed',String(i===index));
    byId('mode'+index).hidden=index!==i;
  });
  document.querySelector('details').open=false;
  for(const field of ['stats','detail','caption','plot','inside','program','method','traceName']) set(field,'');
  run();
}
function fail(message) {
  byId('run').disabled=false;
  flag('Check input',true);
  for(const field of ['stats','detail','plot','inside','program','method']) set(field,'');
  set('caption',message);
}
worker.onerror=e=>fail(e.message||'This viewer blocked local scripts. Save the HTML and open it directly in a modern browser.');
worker.onmessage=e=>{
  const data=e.data;
  if(data.id!==id)return;
  if(data.error){fail(data.error);return}
  byId('run').disabled=false;
  live=data.result;
  [replaceView,scopeView,etherView][mode](live);
  set('digest','Yosys model  /  RTL '+data.digest.slice(0,12)+'  /  '+live.total.toLocaleString('en-US')+' simulated clocks including SPI');
};
tabs.forEach((t,i)=>t.onclick=()=>changeMode(i));
byId('device').addEventListener('change',()=>{
  if(byId('device').value==='1')byId('bits').value='11111011';
  else byId('bits').value='1011111011';
});
document.querySelector('form').onsubmit=e=>{e.preventDefault();run()};
for(const key of ['alias','mutate','phase','device','period'])byId(key).onchange=run;
byId('etherWindow').onchange=()=>{if(mode===2&&live)etherView(live)};
for(const key of ['bits','payload'])byId(key).oninput=()=>{flag('Edited · run to update',true);live=null;id++;byId('pcap')?.remove();byId('run').disabled=false};
byId('phase').oninput=()=>set('angle',(+byId('phase').value*25/128).toFixed(1)+' ns');
byId('phase').oninput();
changeMode(0);
