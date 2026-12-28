// Motion summary between two GPS points: how much the phone shook and how far it turned.
// Only three numbers leave the phone, never the raw sensor data.
//
//   shake   standard deviation of the acceleration (m/s2)
//   turn_a  rotation around the direction of gravity (degrees), axis order of the W3C text (z, x, y)
//   turn_b  the same with the axis order that some browsers use (x, y, z)
//
// Turning around gravity means the phone can lie in any position in the car or pocket.

const Motion = {
  n: 0, mean: 0, m2: 0, a: 0, b: 0, heard: 0, last: null, since: performance.now(), on: false,

  handle(e) {
    const g = e.accelerationIncludingGravity, r = e.rotationRate;
    if (!g || g.x == null || !r || r.alpha == null) return;     // no gyroscope: send nothing
    const now = performance.now(), size = Math.hypot(g.x, g.y, g.z);
    this.on = true;
    this.n++;                                                    // running mean and variance (Welford)
    const d = size - this.mean;
    this.mean += d / this.n;
    this.m2 += d * (size - this.mean);
    const dt = this.last == null ? 0 : (now - this.last) / 1000;
    this.last = now;
    if (dt > 0 && dt < 0.5 && size > 1) {                        // a longer pause = the page was asleep
      this.heard += dt;
      this.a += ((r.beta * g.x + r.gamma * g.y + r.alpha * g.z) / size) * dt;
      this.b += ((r.alpha * g.x + r.beta * g.y + r.gamma * g.z) / size) * dt;
    }
  },

  // the summary since the last call, or nulls when the sensor was silent for more than half of the time
  take() {
    const total = (performance.now() - this.since) / 1000, ok = this.n > 5 && this.heard > total / 2;
    const out = ok ? { shake: +Math.sqrt(this.m2 / this.n).toFixed(3), turn_a: +this.a.toFixed(1), turn_b: +this.b.toFixed(1) }
      : { shake: null, turn_a: null, turn_b: null };
    Object.assign(this, { n: 0, mean: 0, m2: 0, a: 0, b: 0, heard: 0, since: performance.now() });
    return out;
  },

  start() { addEventListener("devicemotion", (e) => this.handle(e)); },
};

// Always listen: some browsers send the data at once, others only after a tap on the button.
const motionButton = document.getElementById("motion-btn");
const canAsk = Boolean(window.DeviceMotionEvent && DeviceMotionEvent.requestPermission);
Motion.start();
motionButton.onclick = async () => {
  try { await DeviceMotionEvent.requestPermission(); } catch (e) { /* refused: tracking works without it */ }
};
setInterval(() => {
  motionButton.hidden = Motion.on || !canAsk;
  document.getElementById("motion").textContent = Motion.on ? "on" : canAsk ? "off, tap to allow" : "not available (tracking still works)";
}, 1000);
