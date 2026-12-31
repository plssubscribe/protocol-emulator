// SPDX-License-Identifier: Apache-2.0
// External test jig. Drive the request and symbol pins. Measure the reply
// after every edge. Python also tests a version using 3 on-chip observers.
function instrument(chip) {
  return bits=>{
    chip.pins=0;
    chip.cmd(5,0,1);
    for(let i=0;i<6;i++) {
      chip.sample(0);
      demand(chip.oe===(i===0?0:4) && !chip.out,'Unexpected startup drive');
    }
    const replies=[];
    for(const b of bits) {
      let start=0,width=0;
      for(let t=1;t<=64;t++) {
        chip.sample(b==='1'?3:1);
        demand(chip.oe===4,'Probe pin released');
        if(chip.out&4) {
          if(!start) start=t;
          width++;
        } else if(width) {
          replies.push([start,width]);
          break;
        }
      }
      for(let t=0;t<5;t++) {
        chip.sample(0);
        demand(chip.oe===4 && !chip.out,'Invalid idle level');
      }
    }
    chip.cmd(6,0,1);
    demand(replies.length===bits.length,'Incomplete pulse sequence');
    return replies;
  };
}

// Specialize a second learner to periodic run-length devices. It only
// receives a reset/query function. The target's image is never an argument.
function identifyCounter(ask) {
  const equal=(a,b)=>a[0]===b[0]&&a[1]===b[1];
  const scan=ask('1'.repeat(256));
  const n=1+scan.findIndex(r=>!equal(r,scan[0]));
  demand(n>=2 && n<=256,'Period outside 2–256');
  const normal=scan[0], special=scan[n-1];
  const validate=(replies,cycle)=>replies.forEach((v,i)=>{
    demand(equal(v,cycle(i)?special:normal),'Counter hypothesis rejected');
  });
  validate(scan,i=>(i+1)%n===0);
  const challenge='1'.repeat(n-1)+'0'+'1'.repeat(2*n);
  validate(ask(challenge),i=>i===2*n-1||i===3*n-1);
  const [latency,w]=normal, wait=latency-6, [l,x]=special, late=l-latency;
  demand(wait>=0 && wait<=255 && late>=1 && late<4096 &&
         w>=2 && w<=17 && x>=3 && x<=18,'Timing outside supported range');
  const code=[0x5000+n-1,0x1040,0x3000,0x3008+16*wait,0x4028,0x5000+n-1,
              0x1044+(w-2)*256,0x41e1,0x6006,0x2000+late-1,0x1044+(x-3)*256,0x41e0];
  const listing=['reset: setx '+(n-1),'arm: drive 4 0','  wait p0 0','  wait p0 1 '+wait,
    '  br p1 count','  setx '+(n-1),'regular: drive 4 4 '+(w-2),'  jmp arm',
    'count: loop regular','  delay '+late,'  drive 4 4 '+(x-3),'  jmp reset'];
  return {code,fault:9,states:n,assembly:listing.join('\n'),measurements:256+challenge.length};
}
