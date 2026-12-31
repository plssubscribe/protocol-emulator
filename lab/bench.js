// SPDX-License-Identifier: Apache-2.0
// Worker-side driver. Only top-level chip pins cross the model boundary.
function demand(ok, reason) {
  if (!ok) throw new Error(reason);
}
class Host {
  constructor() {
    this.core = createCore();
    this.pins = 255;
    this.ticks = 0;
    for (let i=0;i<8;i++) this.clock(1, +(i>=4));
  }
  clock(ui=1, reset=1) {
    this.ticks++;
    const data = this.core.tick(ui,this.pins,reset);
    this.status = data>>>16; this.oe = data>>8 & 255; this.out = data & 255;
    demand(!(this.status & 96), 'Lane fault, rejected command or pin conflict');
  }
  cmd(op,lane=0,arg=0) {
    const bytes = [(op<<4)|(lane<<2),arg>>>24,arg>>>16 & 255,arg>>>8 & 255,arg&255];
    const drive = (levels,n)=>{ for(let i=0;i<n;i++) this.clock(levels); };
    // Five core ticks per SCLK half-cycle and one complete CS gap.
    drive(1,5);
    let response = 0;
    for(const byte of bytes) for (let i=7;i>=0;i--) {
      const mosi = (byte>>i & 1)<<2;
      drive(mosi,5);
      response = (response<<1 | (this.status&1))>>>0;
      drive(mosi|2,5);
    }
    drive(0,5);
    drive(1,3); // STOP at the synchronized commit edge
    return response;
  }
  load(lane,words) {
    this.cmd(1,lane);
    for(const w of words) this.cmd(2,lane,w);
    const status = this.cmd(0,lane);
    demand((status&127)===5 && (status>>18&63)===words.length,'SPI program load failed');
  }
  sample(pins) {
    this.pins = pins;
    this.clock();
  }
}

function replaceExperiment(bits,mutate,period=0) {
  demand(/^[01]{1,48}$/.test(bits),'Enter between 1 and 48 binary commands');
  const chip = new Host(), original=[], learned=[], labels=[], strobe=[];
  chip.pins=0;
  const target=FW.counter.slice();
  let fw={states:FW.states,code:FW.clone,assembly:FW.assembly,fault:FW.fault};
  if(period) {
    demand(Number.isInteger(period) && period>=2 && period<=256,'Choose a period between 2 and 256');
    target[0]=0x5000+period-1;
  }
  chip.load(0,target);
  if(period) fw=identifyCounter(instrument(chip));
  const clone=fw.code.slice();
  if(mutate) clone[fw.fault]++;
  chip.load(2,clone);
  chip.cmd(5,0,5);
  const t0 = chip.ticks;
  for(let i=0;i<6;i++) {
    chip.sample(0);
    demand(chip.oe===(i===0?0:68) && !chip.out,'Unequal startup');
  }
  let miss=null, delayed=0;
  // Place the boundary within five commands of the visible window.
  const prefix=period?Math.max(fw.states-5,0):0;
  let hidden=0;
  for(const [k,b] of [...('1'.repeat(prefix)+bits)].entries()) {
    if(k===prefix) {
      demand(miss===null && !delayed,'Mismatch before visible window');
      hidden=original.length;
      original.length=learned.length=labels.length=strobe.length=0;
    }
    const left=original.length;
    labels.push({at:left,label:b});
    let high=false;
    for(let n=0;n<64;n++) {
      const request=!high || original.at(-1) || learned.at(-1);
      const pins=request?(b==='1'?51:17):0;
      chip.sample(pins);
      demand(chip.oe===68,'Unexpected driver mask');
      original.push(chip.out>>2&1); learned.push(chip.out>>6&1);
      strobe.push(+!!request);
      if(original.at(-1)!==learned.at(-1) && miss===null) miss=original.length-1;
      if(original.at(-1)) high=true;
      if(high && !original.at(-1) && !learned.at(-1)) {
        if(n>14) delayed++;
        break;
      }
    }
    demand(high && !original.at(-1) && !learned.at(-1),'No response within 64 clocks');
    for(let n=0;n<5;n++) {
      chip.sample(0); strobe.push(0);
      original.push(chip.out>>2&1); learned.push(chip.out>>6&1);
      demand((chip.out&68)===0,'Nonzero idle level');
    }
  }
  return {original,learned,strobe,labels,miss,delayed,n:bits.length,active:chip.ticks-t0,
          total:chip.ticks,assembly:fw.assembly,probes:FW.probes,words:clone.length,states:fw.states,
          prefix,hidden,measurements:fw.measurements,clone};
}

function scopeExperiment(aliased,phase) {
  const chip = new Host();
  FW.samplers.forEach((code,i)=>chip.load(i,code));
  chip.cmd(5,0,15);
  const period=aliased?1024:1016, size=period/8;
  for(let n=0;n<144;n++) {
    const phaseTick=(n*128-phase+period)%period;
    chip.sample(254|+(phaseTick<90 || (phaseTick>=376 && phaseTick<438)));
    demand(!chip.oe,'Sampler must be passive');
  }
  demand(!(chip.status & 128),'Late capture');
  const raw=Array(128), folded=Array(size).fill(null);
  let first=null;
  FW.lanes.forEach((lane,i)=>{
    for(const [block,skew] of FW.schedule[i]) {
      const r=chip.cmd(4,lane);
      demand(r>>>31,'Missing capture block');
      const origin=((r>>8&65535)-skew)&65535;
      if(first===null) first=origin;
      demand(origin===first,'Timestamp inconsistency');
      for(let j=0;j<8;j++) raw[8*block+j]=r>>(7-j)&1;
    }
  });
  raw.forEach((v,n)=>{
    const bin=n*16%size;
    demand(folded[bin]===null || folded[bin]===v,'Conflicting phases');
    folded[bin]=v;
  });
  const coverage=folded.filter(v=>v!==null).length, widths=[];
  if(coverage===size) for(let j=0;j<size;j++) {
    if(folded[j] && !folded[(j+size-1)%size]) {
      let count=0;
      while(count<size && folded[(j+count)%size]) count++;
      widths.push(count*25/16);
    }
  }
  return {raw,folded,coverage,widths,total:chip.ticks};
}

function ethernetExperiment(text) {
  const input = [...new TextEncoder().encode(text)];
  demand(input.length<=46, 'The payload must fit in 46 UTF-8 bytes');
  const body=FW.header.concat(input,Array(46-input.length).fill(0));
  let crc=-1;
  for(const byte of body) {
    crc ^= byte;
    for(let i=0;i<8;i++) crc = (crc>>>1) ^ ((crc&1)?0xedb88320:0);
  }
  const fcs=[0,8,16,24].map(shift=>~crc>>>shift & 255);
  const images=FW.ether.map(a=>a.slice());
  FW.slots.forEach(([lane,pc],i)=>{ images[lane][pc]|=body[i+14]; });
  const chip=new Host(), pos=[],neg=[];
  images.forEach((code,lane)=>chip.load(lane,code));
  fcs.forEach(b=>chip.cmd(3,2,b));
  chip.cmd(5,0,15);
  let gap=0;
  for(let t=0;t<3100;t++) {
    chip.sample((chip.out&chip.oe)|(255&~chip.oe));
    if(chip.oe&3) {
      demand((chip.oe&3)===3 && !gap, 'Interrupted transmit');
      pos.push(chip.out&1); neg.push(chip.out>>1&1);
    } else if(pos.length) gap++;
    if(!(chip.status&128)) break;
  }
  demand(pos.length===2304 && gap>=384 && !chip.oe && !(chip.status&128),'Invalid frame duration');
  const decoded=Array(72).fill(0);
  let residue=-1;
  for(let n=0;n<pos.length;n+=4) {
    const bit=pos[n+2];
    for(let j=0;j<4;j++) {
      demand(pos[n+j] === (j<2?1-bit:bit) && pos[n+j]!==neg[n+j], 'Invalid Manchester pair');
    }
    decoded[n>>5] |= bit << (n>>2&7);
    if(n>=256) residue=(residue<<1)^(((residue>>>31)^bit)?0x04c11db7:0);
  }
  demand((residue>>>0)===0xc704dd7b,'Bad wire residue');
  demand([...Array(7).fill(85),213,...body,...fcs].every((v,i)=>v===decoded[i]),'Different payload');
  return {pos,neg,decoded,bytes:input.length,gap,total:chip.ticks};
}

self.onmessage = event => {
  const {id,mode,params}=event.data;
  try {
    const run=[replaceExperiment,scopeExperiment,ethernetExperiment][mode];
    self.postMessage({id,mode,result:run(...params),digest:FW.digest});
  } catch(e) { self.postMessage({id,mode,error:e.message}); }
};
