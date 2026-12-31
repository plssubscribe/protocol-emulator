// SPDX-License-Identifier: Apache-2.0
// Exercise all periods using the actual worker from the distributed lab.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync(process.argv[2]||'docs/PinRelay-lab.html','utf8');
let answer;
const self={postMessage:r=>{answer=r}};
vm.runInNewContext(html.split('id="worker">')[1].split('</script>')[0],{self,TextEncoder});
function test(...params){
  self.onmessage({data:{mode:0,params}});
  if(answer.error) throw Error(answer.error);
  return answer.result;
}
const table=[];
for(let n=2;n<=256;n++){
  const ok=test('111110111111111101110',false,n);
  const witness=test('11111',true,n);
  assert.equal(ok.miss,null);
  assert.equal(ok.states,n);
  assert.equal(ok.measurements,256+3*n);
  assert.equal(witness.miss,(Math.min(n,5)-1)*16+12);
  table.push({n,words:ok.clone,first_bad_tick:witness.miss,prelude:witness.prefix,observations:ok.measurements});
}
fs.writeFileSync('build/periods.json',JSON.stringify(table)+'\n');
console.log('PASS: observed all 255 periods and detected the one-tick fault in every case');
