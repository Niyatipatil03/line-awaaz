// Captures the mic (input 0) plus optional demo noise (input 1), converts to
// 16 kHz 16-bit PCM and posts ~50 ms chunks to the page.
class PcmCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000; // input samples per output sample
    this.pos = 0;
    this.out = new Int16Array(800);
    this.n = 0;
    this.sumSq = 0;
    this.count = 0;
  }

  process(inputs) {
    const mic = inputs[0] && inputs[0][0];
    const noise = inputs[1] && inputs[1][0];
    if (!mic) return true;
    for (let i = 0; i < mic.length; i++) {
      this.sumSq += mic[i] * mic[i];
      this.count++;
    }
    while (this.pos < mic.length) {
      const i = Math.floor(this.pos);
      let s = mic[i] + (noise ? noise[i] : 0);
      s = Math.max(-1, Math.min(1, s));
      this.out[this.n++] = s < 0 ? s * 0x8000 : s * 0x7fff;
      this.pos += this.ratio;
      if (this.n === this.out.length) {
        const rms = Math.sqrt(this.sumSq / Math.max(1, this.count));
        const copy = this.out.slice(0);
        this.port.postMessage({ pcm: copy.buffer, rms }, [copy.buffer]);
        this.n = 0;
        this.sumSq = 0;
        this.count = 0;
      }
    }
    this.pos -= mic.length;
    return true;
  }
}
registerProcessor('pcm-capture', PcmCapture);
