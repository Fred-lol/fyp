// Run with node: verifies the actual camera function injected into the viewer.
const assert = require('node:assert/strict');
const {fitLoadingCamera} = require('../components/loading_camera.js');
const dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0);
const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const normalize=a=>a.map(v=>v/Math.hypot(...a));
const profiles=[{length:200,width:120,height:120},{length:290,width:160,height:160},
                {length:500,width:220,height:220},{length:1000,width:1000,height:1000}];
const views=[[[.75,.75,1.7],[0,1,0]],[[-1,0,0],[0,1,0]],[[0,0,1],[0,1,0]],[[0,1,0],[0,0,-1]]];
let checks=0;
for(const lorry of profiles) for(const aspect of [320/680,390/680,768/680,1366/680,1920/680]) {
  for(const [dir,up] of views) {
    const fit=fitLoadingCamera(lorry,aspect,44,dir,up);
    const back=normalize(dir),right=normalize(cross(up,back)),vertical=normalize(cross(back,right));
    assert.deepEqual(fit.target,[lorry.length/2,lorry.height/2,lorry.width/2]);
    for(const x of [0,lorry.length]) for(const y of [0,lorry.height]) for(const z of [0,lorry.width]) {
      const relative=[x,y,z].map((v,i)=>v-fit.position[i]);
      const depth=-dot(relative,back);
      assert(depth>fit.near && depth<fit.far);
      assert(Math.abs(dot(relative,right)/(depth*Math.tan(22*Math.PI/180)*aspect))<=1/1.55+1e-9);
      assert(Math.abs(dot(relative,vertical)/(depth*Math.tan(22*Math.PI/180)))<=1/1.55+1e-9);
    }
    checks++;
  }
}
// Front framing depends on opening size, not a huge length-based distance.
const front=fitLoadingCamera(profiles[2],2,44,[-1,0,0],[0,1,0]);
assert(front.distance < 500*2.2);
// Geometry uses the same cm basis; no camera scale is applied to scene objects.
// Compare Side views where the fixed label height does not determine distance.
const a=fitLoadingCamera(profiles[0],1,44,[0,0,1],[0,1,0]);
const b=fitLoadingCamera({length:400,width:240,height:240},1,44,[0,0,1],[0,1,0]);
assert(Math.abs(b.distance/a.distance-2)<1e-12);
assert.throws(()=>fitLoadingCamera({length:0,width:120,height:120},1,44,[1,1,1],[0,1,0]));
console.log(`${checks} camera/view/aspect combinations passed; uniform scale and invalid geometry passed.`);
module.exports = { passedCameraConfigurations: checks, uniformScale: 'passed', invalidGeometry: 'passed' };
