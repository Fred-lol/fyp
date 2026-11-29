/* Camera-only framing. Geometry and coordinates remain in centimetres.
 * Fit all eight cargo corners to the perspective frustum for any aspect ratio.
 * Three.js axes: x=length, y=height, z=width.
 */
function fitLoadingCamera(lorry, aspect, fov, direction, up, padding = 1.55) {
  const dot = (a, b) => a.reduce((sum, value, i) => sum + value * b[i], 0);
  const normalize = a => {
    const norm = Math.hypot(...a);
    if (!norm) throw new Error('Camera direction must be non-zero.');
    return a.map(value => value / norm);
  };
  const cross = (a, b) => [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]];
  const size = [lorry.length, lorry.height, lorry.width];
  if (!size.every(v => Number.isFinite(v) && v > 0) || !Number.isFinite(aspect) || aspect <= 0
      || !Number.isFinite(fov) || fov <= 0 || fov >= 180) {
    throw new Error('Invalid lorry dimensions or camera viewport.');
  }
  const forward = normalize(direction);
  const right = normalize(cross(up, forward));
  const vertical = normalize(cross(forward, right));
  const tanV = Math.tan(fov * Math.PI / 360), tanH = tanV * aspect;
  let distance = 0;
  const fitPoint = corner => {
    const towardsEye = dot(corner, forward);
    distance = Math.max(distance,
      towardsEye + padding * Math.abs(dot(corner, right)) / tanH,
      towardsEye + padding * Math.abs(dot(corner, vertical)) / tanV);
  };
  for (const x of [-size[0]/2, size[0]/2]) {
    for (const y of [-size[1]/2, size[1]/2]) {
      for (const z of [-size[2]/2, size[2]/2]) {
        fitPoint([x,y,z]);
      }
    }
  }
  // Fit the existing direction-label anchors too, without enlarging the truck.
  fitPoint([-size[0]/2, size[1]/2 + 18, 0]);
  fitPoint([size[0]/2, size[1]/2 + 18, 0]);
  const center = size.map(v => v/2), radius = Math.hypot(...size)/2;
  return {
    position: center.map((v,i) => v + forward[i]*distance),
    target: center, up: vertical, distance,
    near: 0.1, far: Math.max(...size)*20 + distance + radius,
  };
}

if (typeof module !== 'undefined') module.exports = { fitLoadingCamera };
