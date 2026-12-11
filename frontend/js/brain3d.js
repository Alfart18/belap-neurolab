/* ==========================================================================
   brain3d.js — Visor Cerebral 3D Clínico BELAP (Three.js + GLSL Offline)
   - Enfocado en verificación clínica de calidad de señal (12ch / 32ch / 64ch)
   - Sistema 10-10 completo case-insensitive (cero colisiones en 32 canales)
   - 3 modos sobrios: Calidad 3D (por defecto), Actividad EEG, Anatomía
   - Prioridad visual automática a electrodos en alerta (Mala / Aceptable)
   ========================================================================== */
(() => {
  if (!window.THREE) {
    window.NeuroBrain3D = null;
    return;
  }
  const THREE = window.THREE;

  function hash3(x, y, z) {
    const h = Math.sin(x * 127.1 + y * 311.7 + z * 74.7) * 43758.5453123;
    return h - Math.floor(h);
  }
  function smoothstep(t) { return t * t * (3 - 2 * t); }
  function lerp(a, b, t) { return a + (b - a) * t; }

  function noise3(x, y, z) {
    const ix = Math.floor(x), iy = Math.floor(y), iz = Math.floor(z);
    const fx = smoothstep(x - ix), fy = smoothstep(y - iy), fz = smoothstep(z - iz);
    const n000 = hash3(ix, iy, iz),     n100 = hash3(ix + 1, iy, iz);
    const n010 = hash3(ix, iy + 1, iz), n110 = hash3(ix + 1, iy + 1, iz);
    const n001 = hash3(ix, iy, iz + 1), n101 = hash3(ix + 1, iy, iz + 1);
    const n011 = hash3(ix, iy + 1, iz + 1), n111 = hash3(ix + 1, iy + 1, iz + 1);
    return lerp(
      lerp(lerp(n000, n100, fx), lerp(n010, n110, fx), fy),
      lerp(lerp(n001, n101, fx), lerp(n011, n111, fx), fy),
      fz
    );
  }

  function corticalFold(x, y, z) {
    const wx = noise3(x * 1.65 + 3.1, y * 1.65 - 1.7, z * 1.65 + 5.2) - 0.5;
    const wy = noise3(x * 1.65 - 4.3, y * 1.65 + 2.9, z * 1.65 - 2.1) - 0.5;
    const wz = noise3(x * 1.65 + 1.4, y * 1.65 + 6.1, z * 1.65 + 0.8) - 0.5;
    const px = x + wx * 0.52, py = y + wy * 0.52, pz = z + wz * 0.52;
    let sum = 0, amp = 0.56, freq = 4.2;
    for (let o = 0; o < 4; o++) {
      const n = noise3(px * freq, py * freq, pz * freq) * 2.0 - 1.0;
      const ridge = 1.0 - Math.abs(n);
      sum += (ridge * ridge) * amp;
      freq *= 1.72;
      amp *= 0.45;
    }
    return sum;
  }

  function buildHemisphereGeometry(side) {
    const geo = new THREE.SphereGeometry(1.0, 88, 64);
    const pos = geo.attributes.position;
    const sulcusAttr = new Float32Array(pos.count);
    const subcortAttr = new Float32Array(pos.count);

    for (let i = 0; i < pos.count; i++) {
      let x = pos.getX(i), y = pos.getY(i), z = pos.getZ(i);
      const ux = x, uy = y, uz = z;

      x *= 0.56;
      y *= 0.90;
      z *= 1.24;

      const isMedial = (side < 0 && ux > 0) || (side > 0 && ux < 0);
      if (isMedial) x *= 1.0 - 0.62 * Math.pow(Math.abs(ux), 0.72);

      if (uz > 0) {
        x *= 1.0 + 0.08 * uz;
        y += 0.05 * Math.sin(uz * Math.PI);
      } else {
        x *= 1.0 - 0.14 * Math.pow(-uz, 1.5);
        y -= 0.06 * (-uz);
      }

      if (uy < 0) {
        y *= 0.76 + 0.14 * Math.max(0, uz);
        if (uz < -0.15) y += 0.22 * (-uy) * (-uz);
      }

      const tempDist = Math.hypot((uz - 0.04) * 1.4, (uy + 0.36) * 1.9);
      const lateral = isMedial ? 0 : Math.max(0, Math.abs(ux));
      const tempBulge = Math.exp(-tempDist * tempDist * 2.1) * lateral;
      x += side * 0.17 * tempBulge;
      y -= 0.10 * tempBulge;
      z += 0.06 * tempBulge;

      const distSylvian = Math.abs(uy - (-0.10 + uz * 0.28));
      const sylvianMask = (!isMedial && uz > -0.35 && uz < 0.62)
        ? Math.exp(-(distSylvian * distSylvian) / 0.016) * lateral : 0;

      const fold = corticalFold(x * 1.6 + side * 0.32, y * 1.6 + 0.17, z * 1.6 - side * 0.19);
      const sulcusDepth = Math.max(0, Math.min(1, (fold - 0.24) * 1.35));
      const disp = (sulcusDepth - 0.50) * 0.065 - sylvianMask * 0.085;

      const rLen = Math.hypot(x, y, z) || 1;
      x += (x / rLen) * disp + side * 0.42;
      y += (y / rLen) * disp + 0.14;
      z += (z / rLen) * disp;

      pos.setXYZ(i, x, y, z);
      sulcusAttr[i] = Math.max(0, Math.min(1, sulcusDepth - sylvianMask * 0.65));
      subcortAttr[i] = 0.0;
    }

    geo.setAttribute('aSulcus', new THREE.BufferAttribute(sulcusAttr, 1));
    geo.setAttribute('aSubcort', new THREE.BufferAttribute(subcortAttr, 1));
    geo.computeVertexNormals();
    return geo;
  }

  function buildCerebellumGeometry() {
    const geo = new THREE.SphereGeometry(0.45, 48, 34);
    const pos = geo.attributes.position;
    const sulcusAttr = new Float32Array(pos.count);
    const subcortAttr = new Float32Array(pos.count);
    for (let i = 0; i < pos.count; i++) {
      let x = pos.getX(i) * 1.26, y = pos.getY(i) * 0.70, z = pos.getZ(i) * 0.86;
      const vermis = Math.exp(-(x * x) / 0.05);
      z -= vermis * 0.08;
      y += vermis * 0.04;
      const folia = 0.5 + 0.5 * Math.sin(y * 50.0 + Math.cos(x * 12.0) * 0.5);
      const disp = (folia - 0.5) * 0.025;
      const r = Math.hypot(x, y, z) || 1;
      pos.setXYZ(i, x + (x / r) * disp, y + (y / r) * disp - 0.54, z + (z / r) * disp - 0.60);
      sulcusAttr[i] = folia;
      subcortAttr[i] = 1.0;
    }
    geo.setAttribute('aSulcus', new THREE.BufferAttribute(sulcusAttr, 1));
    geo.setAttribute('aSubcort', new THREE.BufferAttribute(subcortAttr, 1));
    geo.computeVertexNormals();
    return geo;
  }

  function buildBrainstemGeometry() {
    const curve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(0, -0.22, -0.10),
      new THREE.Vector3(0, -0.50, -0.18),
      new THREE.Vector3(0, -0.82, -0.27),
      new THREE.Vector3(0, -1.16, -0.35),
    ]);
    const geo = new THREE.TubeGeometry(curve, 28, 0.11, 20, false);
    const pos = geo.attributes.position;
    const sulcusAttr = new Float32Array(pos.count);
    const subcortAttr = new Float32Array(pos.count);
    for (let i = 0; i < pos.count; i++) {
      let x = pos.getX(i), y = pos.getY(i), z = pos.getZ(i);
      const pons = Math.exp(-Math.pow((y + 0.48) / 0.18, 2));
      const taper = y < -0.65 ? Math.max(0.55, 1.0 - (-0.65 - y) * 0.65) : 1.0;
      pos.setXYZ(i, x * taper * (1.0 + 0.32 * pons), y, z + 0.06 * pons * (z > -0.18 ? 1 : 0));
      sulcusAttr[i] = 0.5;
      subcortAttr[i] = 1.0;
    }
    geo.setAttribute('aSulcus', new THREE.BufferAttribute(sulcusAttr, 1));
    geo.setAttribute('aSubcort', new THREE.BufferAttribute(subcortAttr, 1));
    geo.computeVertexNormals();
    return geo;
  }

  // ---- Sistema 10-10 completo en 3D (64 posiciones, búsqueda case-insensitive) ----
  const RAW_POS_3D = {
    Fp1: [-0.36, 0.54, 1.12], Fpz: [ 0.00, 0.56, 1.16], Fp2: [ 0.36, 0.54, 1.12],
    AF7: [-0.66, 0.40, 0.90], AF3: [-0.42, 0.74, 0.88], AFz: [ 0.00, 0.78, 0.92], AF4: [ 0.42, 0.74, 0.88], AF8: [ 0.66, 0.40, 0.90],
    F9:  [-0.92, 0.05, 0.58], F7:  [-0.84, 0.24, 0.56], F5:  [-0.68, 0.58, 0.56], F3:  [-0.50, 0.84, 0.54], F1:  [-0.25, 0.92, 0.56],
    Fz:  [ 0.00, 0.94, 0.58], F2:  [ 0.25, 0.92, 0.56], F4:  [ 0.50, 0.84, 0.54], F6:  [ 0.68, 0.58, 0.56], F8:  [ 0.84, 0.24, 0.56], F10: [ 0.92, 0.05, 0.58],
    FT9: [-0.98, 0.02, 0.28], FT7: [-0.94, 0.16, 0.26], FC5: [-0.88, 0.44, 0.26], FC3: [-0.66, 0.78, 0.26], FC1: [-0.34, 0.96, 0.28],
    FCz: [ 0.00, 1.01, 0.28], FC2: [ 0.34, 0.96, 0.28], FC4: [ 0.66, 0.78, 0.26], FC6: [ 0.88, 0.44, 0.26], FT8: [ 0.94, 0.16, 0.26], FT10:[ 0.98, 0.02, 0.28],
    T7:  [-0.98, 0.06,-0.02], C5:  [-0.86, 0.48,-0.02], C3:  [-0.62, 0.86,-0.02], C1:  [-0.32, 1.00,-0.02],
    Cz:  [ 0.00, 1.04,-0.02], C2:  [ 0.32, 1.00,-0.02], C4:  [ 0.62, 0.86,-0.02], C6:  [ 0.86, 0.48,-0.02], T8:  [ 0.98, 0.06,-0.02],
    TP9: [-0.96,-0.04,-0.34], TP7: [-0.92, 0.12,-0.34], CP5: [-0.86, 0.42,-0.34], CP3: [-0.64, 0.76,-0.36], CP1: [-0.34, 0.94,-0.36],
    CPz: [ 0.00, 0.98,-0.36], CP2: [ 0.34, 0.94,-0.36], CP4: [ 0.64, 0.76,-0.36], CP6: [ 0.86, 0.42,-0.34], TP8: [ 0.92, 0.12,-0.34], TP10:[ 0.96,-0.04,-0.34],
    P9:  [-0.88,-0.04,-0.64], P7:  [-0.82, 0.14,-0.64], P5:  [-0.68, 0.50,-0.66], P3:  [-0.50, 0.78,-0.66], P1:  [-0.25, 0.86,-0.68],
    Pz:  [ 0.00, 0.88,-0.70], P2:  [ 0.25, 0.86,-0.68], P4:  [ 0.50, 0.78,-0.66], P6:  [ 0.68, 0.50,-0.66], P8:  [ 0.82, 0.14,-0.64], P10: [ 0.88,-0.04,-0.64],
    PO7: [-0.62, 0.26,-0.94], PO3: [-0.38, 0.54,-0.98], POz: [ 0.00, 0.56,-1.04], PO4: [ 0.38, 0.54,-0.98], PO8: [ 0.62, 0.26,-0.94],
    O1:  [-0.34, 0.24,-1.16], Oz:  [ 0.00, 0.26,-1.20], O2:  [ 0.34, 0.24,-1.16], Iz:  [ 0.00, 0.00,-1.18],
    A1:  [-1.02,-0.16,-0.08], A2:  [ 1.02,-0.16,-0.08], M1:  [-1.00,-0.18,-0.16], M2:  [ 1.00,-0.18,-0.16],
  };
  const POS_3D_MAP = new Map();
  Object.entries(RAW_POS_3D).forEach(([k, v]) => POS_3D_MAP.set(k.toLowerCase(), v));

  function lookupPos3D(chName, idx, total) {
    const clean = String(chName || '').replace(/^eeg[_-]?/i, '').trim().toLowerCase();
    if (POS_3D_MAP.has(clean)) return POS_3D_MAP.get(clean);
    // Fallback distribuido hemisféricamente (nunca apila electrodos)
    const phi = Math.acos(1 - 0.85 * ((idx + 0.5) / Math.max(1, total)));
    const theta = Math.PI * (1 + Math.sqrt(5)) * idx;
    return [
      Math.sin(phi) * Math.cos(theta) * 0.92,
      Math.cos(phi) * 0.92 + 0.12,
      Math.sin(phi) * Math.sin(theta) * 1.15,
    ];
  }

  // ---- Shaders GLSL Clínicos (Calidad 3D / Actividad EEG / Anatomía) ----
  const CORTEX_VERT = `
    attribute float aSulcus;
    attribute float aSubcort;
    varying vec3 vNormalW;
    varying vec3 vViewDirW;
    varying vec3 vPosLocal;
    varying float vSulcus;
    varying float vSubcort;

    void main() {
      vSulcus = aSulcus;
      vSubcort = aSubcort;
      vPosLocal = position;
      vec4 wp = modelMatrix * vec4(position, 1.0);
      vNormalW = normalize(mat3(modelMatrix) * normal);
      vViewDirW = normalize(cameraPosition - wp.xyz);
      gl_Position = projectionMatrix * viewMatrix * wp;
    }
  `;

  const CORTEX_FRAG = `
    precision highp float;
    uniform float uTime;
    uniform int uMode; // 0=Calidad 3D (clínico), 1=Actividad EEG térmica, 2=Anatomía azul
    uniform int uElecCount;
    uniform vec3 uElecPos[32];
    uniform float uElecAct[32];
    uniform float uElecQual[32]; // 0=off, 1=ok, 2=warn, 3=bad, 4=sat

    varying vec3 vNormalW;
    varying vec3 vViewDirW;
    varying vec3 vPosLocal;
    varying float vSulcus;
    varying float vSubcort;

    vec3 qualColor(float q) {
      if (q > 3.5) return vec3(0.45, 0.52, 0.62); // saturada
      if (q > 2.5) return vec3(0.96, 0.22, 0.22); // mala (rojo alerta)
      if (q > 1.5) return vec3(0.98, 0.68, 0.12); // aceptable (ámbar)
      if (q > 0.5) return vec3(0.12, 0.82, 0.48); // óptima (verde clínico)
      return vec3(0.28, 0.38, 0.52);              // sin señal
    }

    void main() {
      vec3 N = normalize(vNormalW);
      vec3 V = normalize(vViewDirW);
      float ndv = abs(dot(N, V));
      float fresnel = pow(1.0 - ndv, 2.0);
      float rim = pow(1.0 - ndv, 4.2);
      float sulcusVein = pow(1.0 - vSulcus, 2.2);
      float gyri = smoothstep(0.18, 0.88, vSulcus);
      float stemFade = smoothstep(-1.18, -0.70, vPosLocal.y);

      // Radio gaussiano más compacto cuando hay 32 canales para distinguir electrodos vecinos
      float sigma = (uElecCount > 16) ? 10.5 : 5.2;

      float actSum = 0.0, wAct = 0.0001;
      vec3 qCol = vec3(0.0);
      float wQual = 0.0001;
      float maxInfl = 0.0;

      for (int i = 0; i < 32; i++) {
        if (i >= uElecCount) break;
        vec3 d = vPosLocal - uElecPos[i];
        float d2 = dot(d, d);
        float w = exp(-d2 * sigma);
        actSum += uElecAct[i] * w;
        wAct += w;

        // Dar más peso visual a electrodos con alerta (bad/warn) para que resalten de inmediato
        float alertBoost = (uElecQual[i] > 1.5 && uElecQual[i] < 3.5) ? 1.85 : 1.0;
        float wq = exp(-d2 * (sigma * 1.15)) * alertBoost;
        qCol += qualColor(uElecQual[i]) * wq;
        wQual += wq;
        maxInfl = max(maxInfl, w);
      }

      float localAct = clamp(actSum / (wAct + 0.12), 0.0, 1.35) * (1.0 - 0.8 * vSubcort);
      vec3 regionQual = qCol / wQual;

      vec3 col = vec3(0.0);
      float alpha = 0.0;

      if (uMode == 0) {
        // MODO 0: CALIDAD 3D CLÍNICA (Corteza grafito-azulada sobria + regiones de estado verde/ámbar/rojo)
        vec3 neutralShell = mix(vec3(0.08, 0.14, 0.24), vec3(0.28, 0.44, 0.64), fresnel + sulcusVein * 0.45);
        float qualBlend = clamp(maxInfl * 1.35, 0.0, 0.92) * (1.0 - vSubcort);
        vec3 tinted = mix(neutralShell, regionQual * (0.42 + 0.82 * fresnel + 0.45 * sulcusVein), qualBlend);
        col = tinted + vec3(0.75, 0.88, 1.0) * rim * 0.28;
        alpha = clamp((0.12 + fresnel * 0.36 + sulcusVein * 0.18 + qualBlend * 0.14), 0.04, 0.56);
      } else if (uMode == 1) {
        // MODO 1: ACTIVIDAD EEG TÉRMICA
        vec3 shell = mix(vec3(0.04, 0.11, 0.28), vec3(0.16, 0.46, 0.94), fresnel + sulcusVein * 0.55);
        float heat = clamp((localAct - 0.08) * (0.72 + 0.68 * gyri), 0.0, 1.35);
        vec3 fire = mix(vec3(1.0, 0.48, 0.08), vec3(0.98, 0.24, 0.66), smoothstep(0.42, 0.95, heat));
        fire = mix(fire, vec3(1.0, 0.92, 0.78), smoothstep(0.95, 1.30, heat));
        col = shell * (0.38 + 0.88 * fresnel) + fire * pow(max(0.0, heat), 1.25) * 1.35 + vec3(0.4, 0.72, 1.0) * rim * 0.42;
        alpha = clamp(0.10 + fresnel * 0.36 + heat * 0.26 + sulcusVein * 0.14, 0.04, 0.60);
      } else {
        // MODO 2: ANATOMÍA RAYOS-X AZUL
        vec3 deep = vec3(0.03, 0.16, 0.38);
        vec3 ice  = vec3(0.22, 0.64, 0.96);
        col = mix(deep, ice, clamp(fresnel * 1.15 + sulcusVein * 0.7, 0.0, 1.0)) + vec3(0.85, 0.95, 1.0) * (rim * 0.38 + localAct * 0.22);
        alpha = clamp(0.10 + fresnel * 0.36 + sulcusVein * 0.20, 0.04, 0.54);
      }

      col = col / (vec3(1.0) + col * 0.58);
      gl_FragColor = vec4(col, alpha * stemFade);
    }
  `;

  class NeuroBrain3D {
    constructor(canvasEl, labelsLayerEl) {
      this.canvas = canvasEl;
      this.labelsLayer = labelsLayerEl;
      this.mode = 0; // 0 = Calidad 3D por defecto
      this.autoOrbit = false; // Estático por defecto para inspección clínica cómoda; usuario rota cuando quiere
      this.showLabels = true;
      this.selectedChannel = null;
      this.onSelectChannel = null;

      this.camTheta = -0.82;
      this.camPhi = 1.28;
      this.camDist = 4.4;
      this.targetTheta = this.camTheta;
      this.targetPhi = this.camPhi;
      this.targetDist = this.camDist;
      this._userZoomed = false;

      this.elecDefs = [];
      this.elecMeshes = [];
      this.calloutEls = [];
      this.elecStatuses = [];

      this._initRenderer();
      this._buildBrainScene();
      this._bindInteractions();

      this._clock = new THREE.Clock();
      this._rafId = null;
      this._running = false;
    }

    _initRenderer() {
      this.renderer = new THREE.WebGLRenderer({
        canvas: this.canvas,
        antialias: true,
        alpha: true,
        powerPreference: 'high-performance',
      });
      this.renderer.setPixelRatio(Math.min(Math.max(window.devicePixelRatio || 1, 2), 3));
      this.renderer.setClearColor(0x000000, 0);

      this.scene = new THREE.Scene();
      this.camera = new THREE.PerspectiveCamera(35, 1.0, 0.1, 40);
      this.brainGroup = new THREE.Group();
      this.scene.add(this.brainGroup);
    }

    _buildBrainScene() {
      const posArr = [];
      for (let i = 0; i < 32; i++) posArr.push(new THREE.Vector3(0, 0, 0));

      this.cortexUniforms = {
        uTime: { value: 0 },
        uMode: { value: 0 },
        uElecCount: { value: 12 },
        uElecPos: { value: posArr },
        uElecAct: { value: new Float32Array(32) },
        uElecQual: { value: new Float32Array(32) },
      };

      this.cortexMat = new THREE.ShaderMaterial({
        vertexShader: CORTEX_VERT,
        fragmentShader: CORTEX_FRAG,
        uniforms: this.cortexUniforms,
        transparent: true,
        depthWrite: false,
        blending: THREE.AdditiveBlending,
        side: THREE.DoubleSide,
      });

      this.brainGroup.add(
        new THREE.Mesh(buildHemisphereGeometry(-1), this.cortexMat),
        new THREE.Mesh(buildHemisphereGeometry(1), this.cortexMat),
        new THREE.Mesh(buildCerebellumGeometry(), this.cortexMat),
        new THREE.Mesh(buildBrainstemGeometry(), this.cortexMat)
      );

      // Fibras internas muy sutiles para dar volumen espacial
      const fiberMat = new THREE.LineBasicMaterial({
        color: 0x38bdf8,
        transparent: true,
        opacity: 0.12,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      });
      const pairs = [
        ['Fp1', 'O1'], ['Fp2', 'O2'], ['F3', 'P3'], ['F4', 'P4'],
        ['F3', 'F4'], ['P3', 'P4'], ['T7', 'T8'], ['C3', 'C4'],
      ];
      pairs.forEach(([a, b]) => {
        const pa = RAW_POS_3D[a], pb = RAW_POS_3D[b];
        if (!pa || !pb) return;
        const vA = new THREE.Vector3(pa[0] * 0.82, pa[1] * 0.82, pa[2] * 0.82);
        const vB = new THREE.Vector3(pb[0] * 0.82, pb[1] * 0.82, pb[2] * 0.82);
        const mid = vA.clone().add(vB).multiplyScalar(0.32);
        mid.y += 0.10;
        const pts = new THREE.CatmullRomCurve3([vA, mid, vB]).getPoints(24);
        this.brainGroup.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), fiberMat));
      });

      this.electrodesGroup = new THREE.Group();
      this.brainGroup.add(this.electrodesGroup);
    }

    setMontage(channelNames) {
      while (this.electrodesGroup.children.length) {
        this.electrodesGroup.remove(this.electrodesGroup.children[0]);
      }
      if (this.labelsLayer) this.labelsLayer.replaceChildren();
      this.elecDefs = [];
      this.elecMeshes = [];
      this.calloutEls = [];
      this.elecStatuses = [];

      const list = (channelNames || []).slice(0, 32);
      const isDense = list.length > 16;
      this.cortexUniforms.uElecCount.value = list.length;

      const sphereGeo = new THREE.SphereGeometry(isDense ? 0.026 : 0.032, 16, 12);
      const haloGeo = new THREE.RingGeometry(isDense ? 0.034 : 0.042, isDense ? 0.046 : 0.056, 24);

      list.forEach((ch, idx) => {
        const clean = String(ch || '').replace(/^eeg[_-]?/i, '').trim() || `Ch${idx + 1}`;
        const coords = lookupPos3D(clean, idx, list.length);
        const vPos = new THREE.Vector3(coords[0], coords[1], coords[2]);
        this.cortexUniforms.uElecPos.value[idx].copy(vPos);
        this.cortexUniforms.uElecAct.value[idx] = 0.0;
        this.cortexUniforms.uElecQual.value[idx] = 0.0;

        const coreMat = new THREE.MeshBasicMaterial({ color: 0x64748b });
        const haloMat = new THREE.MeshBasicMaterial({
          color: 0x64748b,
          side: THREE.DoubleSide,
          transparent: true,
          opacity: 0.72,
          blending: THREE.AdditiveBlending,
          depthWrite: false,
        });

        const core = new THREE.Mesh(sphereGeo, coreMat);
        core.position.copy(vPos);
        const halo = new THREE.Mesh(haloGeo, haloMat);
        halo.position.copy(vPos).multiplyScalar(1.018);
        halo.lookAt(vPos.clone().multiplyScalar(2.0));

        this.electrodesGroup.add(core, halo);
        this.elecDefs.push({ name: clean, key: clean.toLowerCase(), pos: vPos, idx });
        this.elecMeshes.push({ core, halo, coreMat, haloMat });
        this.elecStatuses.push('none');

        if (this.labelsLayer) {
          const el = document.createElement('div');
          el.className = 'e3d-callout';
          el.innerHTML = `<span class="e3d-sq"></span><span class="e3d-txt">${clean}</span>`;
          el.onclick = () => {
            this.selectedChannel = (this.selectedChannel === idx) ? null : idx;
            this.calloutEls.forEach((c, ci) => c.classList.toggle('selected', ci === this.selectedChannel));
            this.onSelectChannel?.(this.selectedChannel, clean);
          };
          this.labelsLayer.appendChild(el);
          this.calloutEls.push(el);
        }
      });
    }

    // Actualiza electrodos emparejando por nombre (soporta 12ch y 32ch sin pisar el montaje elegido)
    updateFromMonitor(activeMon, expectedMontage) {
      const targetList = (expectedMontage && expectedMontage.length) ? expectedMontage : this.elecDefs.map(e => e.name);
      const sameMontage =
        targetList.length === this.elecDefs.length &&
        targetList.every((n, i) => String(n).toLowerCase() === this.elecDefs[i]?.key);
      if (!sameMontage && targetList.length) {
        this.setMontage(targetList);
      }

      // Indexar ondas y calidad por nombre normalizado de canal (filtrando sequenceNumber)
      const waveMap = new Map();
      const qualMap = new Map();
      if (activeMon && activeMon.modality === 'eeg') {
        const waves = activeMon.waves || [];
        const quals = activeMon.quality || [];
        waves.forEach((w, i) => {
          const raw = String(w.label || '').replace(/^eeg[_-]?/i, '').trim().toLowerCase();
          if (raw === 'sequencenumber' || raw === 'seq') return;
          waveMap.set(raw, w);
          waveMap.set(`__idx_${i}`, w);
        });
        quals.forEach((q, i) => {
          const raw = String(q.label || '').replace(/^eeg[_-]?/i, '').trim().toLowerCase();
          if (raw === 'sequencenumber' || raw === 'seq') return;
          qualMap.set(raw, q);
          qualMap.set(`__idx_${i}`, q);
        });
      }

      for (let i = 0; i < this.elecDefs.length; i++) {
        const def = this.elecDefs[i];
        const q = qualMap.get(def.key) || (activeMon && (activeMon.quality || []).length === this.elecDefs.length ? qualMap.get(`__idx_${i}`) : null);
        const w = waveMap.get(def.key) || (activeMon && (activeMon.waves || []).length === this.elecDefs.length ? waveMap.get(`__idx_${i}`) : null);

        let qCode = 0.0, hex = 0x64748b, cssHex = '#64748b', stName = 'none', normAct = 0.0, rmsTxt = '';
        if (q || w) {
          const rms = q?.rms_uv != null ? Number(q.rms_uv) : 12.0;
          if (Number.isFinite(rms)) rmsTxt = ` · ${rms.toFixed(0)}µV`;
          let inst = 0;
          if (w?.values?.length > 4) {
            const tail = w.values;
            inst = Math.abs(tail[tail.length - 1] - tail[tail.length - 4]);
          }
          normAct = Math.max(0.08, Math.min(1.25, ((Number.isFinite(rms) ? rms : 0) / 28.0) * 0.72 + (inst / 45.0) * 0.45));

          stName = q?.status || 'ok';
          if (stName === 'ok')             { qCode = 1.0; hex = 0x22c55e; cssHex = '#22c55e'; }
          else if (stName === 'warn')      { qCode = 2.0; hex = 0xf59e0b; cssHex = '#f59e0b'; }
          else if (stName === 'bad')       { qCode = 3.0; hex = 0xef4444; cssHex = '#ef4444'; }
          else if (stName === 'saturated') { qCode = 4.0; hex = 0x475569; cssHex = '#475569'; }
        }

        this.elecStatuses[i] = stName;
        this.cortexUniforms.uElecAct.value[i] = normAct;
        this.cortexUniforms.uElecQual.value[i] = qCode;

        const m = this.elecMeshes[i];
        if (m) {
          m.coreMat.color.setHex(hex);
          m.haloMat.color.setHex(hex);
          const alertScale = (stName === 'bad') ? 1.45 : (stName === 'warn' ? 1.25 : 1.0);
          const s = (this.selectedChannel === i ? 1.6 : alertScale) + normAct * 0.22;
          m.halo.scale.set(s, s, s);
        }

        const el = this.calloutEls[i];
        if (el) {
          el.classList.toggle('alert-bad', stName === 'bad');
          const sq = el.querySelector('.e3d-sq');
          const tx = el.querySelector('.e3d-txt');
          if (sq) sq.style.background = cssHex;
          if (tx) tx.textContent = `${def.name}${rmsTxt}`;
        }
      }
    }

    setMode(m) {
      this.mode = Number(m) || 0;
      this.cortexUniforms.uMode.value = this.mode;
    }
    setShowLabels(v) {
      this.showLabels = !!v;
      if (this.labelsLayer) this.labelsLayer.style.display = this.showLabels ? 'block' : 'none';
    }
    setAutoOrbit(v) { this.autoOrbit = !!v; }
    zoomBy(delta) {
      this._userZoomed = true;
      this.targetDist = Math.max(2.6, Math.min(8.5, this.targetDist + delta));
    }
    _idealDist(aspect) {
      const a = Math.max(0.48, aspect || 1.0);
      return a < 1.05 ? (4.65 / Math.pow(a, 0.72)) : 4.45;
    }
    resetCamera() {
      this._userZoomed = false;
      this.targetTheta = -0.82;
      this.targetPhi = 1.28;
      this.targetDist = this._idealDist(this.camera?.aspect || 1.0);
    }

    _bindInteractions() {
      let dragging = false, lastX = 0, lastY = 0;
      this.canvas.addEventListener('pointerdown', e => {
        dragging = true;
        lastX = e.clientX;
        lastY = e.clientY;
        this.autoOrbit = false;
        this.canvas.setPointerCapture?.(e.pointerId);
      });
      this.canvas.addEventListener('pointermove', e => {
        if (!dragging) return;
        const dx = e.clientX - lastX;
        const dy = e.clientY - lastY;
        lastX = e.clientX;
        lastY = e.clientY;
        this.targetTheta -= dx * 0.0085;
        this.targetPhi = Math.max(0.25, Math.min(Math.PI - 0.25, this.targetPhi - dy * 0.0085));
      });
      const stop = () => { dragging = false; };
      this.canvas.addEventListener('pointerup', stop);
      this.canvas.addEventListener('pointercancel', stop);
      this.canvas.addEventListener('wheel', e => {
        e.preventDefault();
        this.zoomBy(e.deltaY * 0.0022);
      }, { passive: false });
    }

    resize() {
      const parent = this.canvas.parentElement;
      if (!parent) return;
      const w = Math.max(260, Math.floor(parent.clientWidth));
      const h = Math.max(260, Math.floor(parent.clientHeight));
      const dpr = Math.min(Math.max(window.devicePixelRatio || 1, 2), 3);
      this.renderer.setPixelRatio(dpr);
      this.renderer.setSize(w, h, false);
      this.camera.aspect = w / h;
      this.camera.updateProjectionMatrix();
      if (!this._userZoomed) {
        const d = this._idealDist(this.camera.aspect);
        this.targetDist = d;
        this.camDist = d;
      }
      this._cssW = w;
      this._cssH = h;
    }

    _projectCallouts() {
      if (!this.showLabels || !this.calloutEls.length) return;
      const w = this._cssW || this.canvas.clientWidth;
      const h = this._cssH || this.canvas.clientHeight;
      if (!w || !h) return;

      const camDir = new THREE.Vector3();
      this.camera.getWorldPosition(camDir).normalize();
      const tmp = new THREE.Vector3();
      const isDense = this.elecDefs.length > 16;

      for (let i = 0; i < this.elecDefs.length; i++) {
        const el = this.calloutEls[i];
        if (!el) continue;
        const st = this.elecStatuses[i];
        const isAlert = (st === 'bad' || st === 'warn' || st === 'saturated');
        const isSel = (this.selectedChannel === i);

        tmp.copy(this.elecDefs[i].pos);
        tmp.applyMatrix4(this.brainGroup.matrixWorld);
        const facing = tmp.clone().normalize().dot(camDir);
        tmp.project(this.camera);

        // En 32ch mostrar siempre la cara frontal visible + cualquier electrodo en alerta o seleccionado
        if (tmp.z > 1.0 || (isDense && facing < 0.08 && !isAlert && !isSel)) {
          el.style.display = 'none';
          continue;
        }

        const sx = Math.max(40, Math.min(w - 40, (tmp.x * 0.5 + 0.5) * w));
        const sy = Math.max(26, Math.min(h - 54, (-tmp.y * 0.5 + 0.5) * h));
        el.style.display = 'inline-flex';
        el.style.left = `${sx.toFixed(1)}px`;
        el.style.top = `${sy.toFixed(1)}px`;
        el.style.opacity = (isSel || isAlert) ? '1' : (facing > 0.0 ? '0.94' : '0.28');
      }
    }

    start() {
      if (this._running) return;
      this._running = true;
      this.resize();
      const loop = () => {
        if (!this._running) return;
        this._rafId = requestAnimationFrame(loop);
        const dt = Math.min(0.05, this._clock.getDelta());
        if (this.autoOrbit) this.targetTheta += dt * 0.25;

        this.camTheta += (this.targetTheta - this.camTheta) * 0.12;
        this.camPhi += (this.targetPhi - this.camPhi) * 0.12;
        this.camDist += (this.targetDist - this.camDist) * 0.12;

        this.camera.position.set(
          this.camDist * Math.sin(this.camPhi) * Math.sin(this.camTheta),
          this.camDist * Math.cos(this.camPhi) + 0.08,
          this.camDist * Math.sin(this.camPhi) * Math.cos(this.camTheta)
        );
        this.camera.lookAt(0, 0.02, 0);

        this.cortexUniforms.uTime.value = this._clock.elapsedTime;
        this.renderer.render(this.scene, this.camera);
        this._projectCallouts();
      };
      loop();
    }

    stop() {
      this._running = false;
      if (this._rafId) cancelAnimationFrame(this._rafId);
      this._rafId = null;
    }
  }

  window.NeuroBrain3D = NeuroBrain3D;
})();
