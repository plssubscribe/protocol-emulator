// Run the exact offline worker, including the serial loader, in Node.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync('build/PinRelay-lab.html','utf8');
let answer;
const self={postMessage:r=>{answer=r}};
vm.runInNewContext(html.split('id="worker">')[1].split('</script>')[0],{self,TextEncoder});
function test(mode,...params){
  self.onmessage({data:{mode,params}});
  if(answer.error) throw Error(answer.error);
  return answer.result;
}
assert.equal(test(0,'11111',false).miss,null);
assert.equal(test(0,'1111',true).miss,null);
assert.notEqual(test(0,'11111',true).miss,null);
assert.deepEqual([...test(1,false,19).widths],[17.1875,12.5]);
assert.equal(test(1,true,19).coverage,8);
for(const payload of ['','PinRelay','A'.repeat(46),'λ']) {
  const frame=test(2,payload);
  assert.equal(frame.pos.length,2304);
  assert.equal(Buffer.from(frame.decoded).subarray(22,22+frame.bytes).toString('utf8'),payload);
}
console.log('PASS: offline model, changed firmware, sampling and alias, Manchester and four payloads');
for(const n of [2,3,5,7,17,100,255,256]) {
  const clean=test(0,'111110111110',false,n);
  assert.equal(clean.miss,null);
  assert.equal(clean.states,n);
  assert.equal(clean.measurements,256+3*n);
  assert.equal(clean.words,12);
  assert.equal(clean.prefix,Math.max(0,n-5));
  assert.equal(test(0,'1'.repeat(Math.min(n-1,4)),true,n).miss,null);
  assert.notEqual(test(0,'11111',true,n).miss,null);
}
console.log('PASS: live discovery and replacement of eight counter periods through 256');
