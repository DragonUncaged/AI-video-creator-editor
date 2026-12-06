// Example scene: "How HTTPS keeps your password private", three steps.
// Copy this folder with `vedit html --init`, then rewrite this file for your video: the steps
// (one per scene in script.json, same ids, same order), the cue phrases, the camera framings and
// the 3D objects. engine.js and style.css stay as they are. README.md explains each field.
import { explainer, clamp, prog, outBack, inOut, lerp, span } from './engine.js';

explainer({
  chip: 'HTTPS',
  topic: 'How your password stays private',
  note: 'Illustration · simplified',
  duration: 15,
  starts: [0, 5, 10],

  steps: [
    { id: 'send', tab: 'SEND', label: 'STEP 1 · YOU LOG IN', accent: 'var(--cyan)',
      head: ['Your', 'password', '*travels'], sub: 'From your laptop to the server, through many networks',
      card: { p: 'Every login sends your password across the internet.',
              rows: [['From', 'your laptop'], ['To', 'the website\'s server']] } },
    { id: 'risk', tab: 'RISK', label: 'STEP 2 · THE RISK', accent: 'var(--red)',
      head: ['Anyone', 'on', 'the', 'path', 'could', '*read', 'it'], sub: 'Without encryption it is plain text',
      card: { p: 'A shared Wi-Fi or a bad router can copy what passes through.',
              rows: [['They see', 'hunter2', 'bad'], ['Encrypted', 'no', 'bad']] } },
    { id: 'fix', tab: 'FIX', label: 'STEP 3 · THE FIX', accent: 'var(--green)',
      head: ['HTTPS', '*scrambles', 'it'], sub: 'Only the server holds the key to read it',
      card: { p: 'TLS encrypts the connection before your password leaves the laptop.',
              rows: [['They see', '9f#Lq!x0…', 'ok'], ['Encrypted', 'yes', 'ok']] } },
  ],

  // cue(step, phrase, fallback): the time the narration says `phrase` in that step.
  cues: (cue) => ({
    t_send: cue(0, 'password', 1.0),
    t_spy: cue(1, 'anyone', 0.5),
    t_read: cue(1, 'read', 2.0),
    t_lock: cue(2, 'scrambles', 1.0),
    t_key: cue(2, 'key', 3.0),
  }),

  recap: {
    items: ['Logins cross many networks', 'HTTPS encrypts them'],
    at: (C, T, DUR) => DUR - 2.4,
    ticks: (C, T, DUR) => [DUR - 2.0, DUR - 1.4],
  },

  frames: [
    { target: [0, 1.0, 0], zoom: 1.2 },
    { target: [0.2, 0.8, 0.6], zoom: 1.25 },
    { target: [0, 1.1, 0], zoom: 1.2 },
  ],

  build({ THREE, scene, C, T, DUR, glowMat, glow, beam, v3, props, label }) {
    const laptop = props.laptop(0x3d8bff);
    laptop.g.position.set(-2.4, 0, 1.4); laptop.g.rotation.y = 0.5; scene.add(laptop.g);
    const server = props.server(0x3ee08f);
    server.g.position.set(2.3, 0, -1.4); server.g.rotation.y = -0.6; scene.add(server.g);
    const spy = props.block(0xff4d5e, 0.8, 1.0);
    spy.g.position.set(1.4, 0, 2.2); scene.add(spy.g);

    const A = v3(-2.0, 0.9, 1.0), B = v3(1.9, 0.9, -1.0);
    const pipeMat = glowMat(0x62d6ff, { opacity: 0.0 });
    const pipe = beam(A, B, 0.05, pipeMat); scene.add(pipe);
    const packetMat = glowMat(0xffffff);
    const packets = [0, 1, 2, 3].map(() => {
      const p = new THREE.Mesh(new THREE.BoxGeometry(0.3, 0.3, 0.3), packetMat);
      p.add(glow(0x62d6ff, 1.0)); scene.add(p); return p;
    });
    const tlsLock = props.lock(0xe9e3d2, 0x3ee08f, 0.38);
    tlsLock.g.position.set(-0.1, 0.9, 0); scene.add(tlsLock.g);

    label({ title: 'Your laptop', sub: 'browser', color: 'var(--blue)', at: () => v3(-2.4, 1.9, 1.4),
      show: (t) => span(t, 0.4, DUR + 1) });
    label({ title: 'Server', sub: 'example.com', color: 'var(--green)', at: () => v3(2.3, 2.0, -1.4),
      show: (t) => span(t, 0.7, DUR + 1) });
    label({ title: 'READABLE ×', color: 'var(--red)', badge: true, at: () => v3(1.4, 1.6, 2.2),
      show: (t) => span(t, C.t_read, C.t_lock, 0.5, 0.4) });
    label({ title: 'ENCRYPTED ✓', color: 'var(--green)', badge: true, at: () => v3(-0.1, 2.0, 0),
      show: (t) => span(t, C.t_lock + 0.4, DUR + 1) });

    return (t) => {
      const pipeIn = clamp(prog(t, C.t_send - 0.3, 0.6));
      pipeMat.opacity = 0.75 * pipeIn;
      // Packets flow from the laptop to the server and turn green once the connection is encrypted.
      const secure = clamp(prog(t, C.t_lock, 0.5));
      packetMat.color.setRGB(lerp(1, 0.24, secure), lerp(1, 0.88, secure), lerp(1, 0.56, secure));
      packets.forEach((p, k) => {
        const u = ((t * 0.5 + k / 4) % 1);
        p.position.copy(A).lerp(B, u);
        p.rotation.set(t * 2 + k, t * 1.5, 0);
        p.visible = pipeIn > 0.5;
      });

      const spyIn = span(t, C.t_spy - 0.2, DUR + 1, 0.6);
      spy.g.visible = spyIn > 0.001;
      spy.g.position.y = lerp(-1.2, 0, outBack(clamp(spyIn)));
      spy.cap.material.opacity = 1 - 0.7 * secure;

      const lockIn = outBack(clamp(prog(t, C.t_lock - 0.1, 0.6)));
      tlsLock.g.visible = lockIn > 0.001;
      tlsLock.g.scale.setScalar(0.38 * Math.max(0.001, lockIn));
      tlsLock.g.rotation.y = 0.6 + 0.2 * Math.sin(t * 1.2);
      laptop.screen.material.opacity = 0.95 * (0.85 + 0.15 * inOut((Math.sin(t * 2) + 1) / 2));
    };
  },
});
