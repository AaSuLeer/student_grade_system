import * as THREE from "../vendor/three/three.module.min.js";

(function () {
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const mobile = window.matchMedia("(max-width: 720px)").matches;
  const endpoint = document.body.dataset.endpoint || "";
  const eligibleEndpoints = new Set(["auth.login", "student.home", "teacher.home", "admin.home"]);
  if (!eligibleEndpoints.has(endpoint)) return;

  function supportsWebGL() {
    try {
      const canvas = document.createElement("canvas");
      return !!(window.WebGLRenderingContext && (canvas.getContext("webgl") || canvas.getContext("experimental-webgl")));
    } catch (_error) {
      return false;
    }
  }

  if (!supportsWebGL()) {
    document.documentElement.classList.add("three-enhance-fallback");
    return;
  }

  const palette = {
    green: 0x315847,
    deepGreen: 0x12251d,
    teal: 0x5bb7a8,
    gold: 0xd6b25c,
    paper: 0xf5ead0,
    ink: 0x23362d,
    rust: 0x7f2f24,
    blue: 0x587ca6
  };

  function makeRenderer(host) {
    const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: !mobile, powerPreference: "low-power" });
    renderer.setClearColor(0x000000, 0);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, mobile ? 1.15 : 1.75));
    renderer.domElement.className = "three-enhance-canvas";
    renderer.domElement.setAttribute("aria-hidden", "true");
    host.appendChild(renderer.domElement);
    return renderer;
  }

  function createMountedScene(host, buildScene) {
    if (!host || host.dataset.threeReady === "true") return null;
    host.dataset.threeReady = "true";
    host.classList.add("three-scene-host");
    const layer = document.createElement("div");
    layer.className = "three-scene-layer";
    layer.setAttribute("aria-hidden", "true");
    host.prepend(layer);

    const renderer = makeRenderer(layer);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(34, 1, 0.1, 100);
    camera.position.set(0, 0, 8);
    scene.add(new THREE.AmbientLight(0xffffff, 1.6));
    const keyLight = new THREE.DirectionalLight(0xffedc0, 1.2);
    keyLight.position.set(-3, 4, 6);
    scene.add(keyLight);
    const fillLight = new THREE.DirectionalLight(0x8ed6c8, 0.55);
    fillLight.position.set(4, -2, 5);
    scene.add(fillLight);

    const state = buildScene({ scene, camera, host }) || {};
    const startTime = window.performance.now();
    let raf = 0;
    let disposed = false;

    const resize = function () {
      const rect = layer.getBoundingClientRect();
      const width = Math.max(1, Math.floor(rect.width));
      const height = Math.max(1, Math.floor(rect.height));
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      renderer.render(scene, camera);
    };

    const tick = function () {
      if (disposed) return;
      const elapsed = (window.performance.now() - startTime) / 1000;
      if (state.animate && !reducedMotion) state.animate(elapsed);
      renderer.render(scene, camera);
      raf = window.requestAnimationFrame(tick);
    };

    const observer = new ResizeObserver(resize);
    observer.observe(layer);
    resize();
    if (state.animate && !reducedMotion) {
      raf = window.requestAnimationFrame(tick);
    } else {
      renderer.render(scene, camera);
    }

    return {
      dispose() {
        disposed = true;
        observer.disconnect();
        if (raf) window.cancelAnimationFrame(raf);
        renderer.dispose();
      }
    };
  }

  function addDust(scene, count, spreadX, spreadY, color, opacity) {
    const geometry = new THREE.BufferGeometry();
    const positions = [];
    for (let index = 0; index < count; index += 1) {
      positions.push(
        (Math.random() - 0.5) * spreadX,
        (Math.random() - 0.5) * spreadY,
        (Math.random() - 0.5) * 1.8
      );
    }
    geometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
    const material = new THREE.PointsMaterial({
      color,
      size: mobile ? 0.018 : 0.026,
      transparent: true,
      opacity,
      depthWrite: false
    });
    const points = new THREE.Points(geometry, material);
    scene.add(points);
    return points;
  }

  function makePaper(width, height, color, opacity, depth) {
    return new THREE.Mesh(
      new THREE.BoxGeometry(width, height, depth || 0.018),
      new THREE.MeshStandardMaterial({
        color,
        roughness: 0.82,
        metalness: 0.02,
        transparent: true,
        opacity
      })
    );
  }

  function makeGrid(width, height, columns, rows, color, opacity) {
    const points = [];
    for (let column = 0; column <= columns; column += 1) {
      const x = -width / 2 + (width / columns) * column;
      points.push(new THREE.Vector3(x, -height / 2, 0), new THREE.Vector3(x, height / 2, 0));
    }
    for (let row = 0; row <= rows; row += 1) {
      const y = -height / 2 + (height / rows) * row;
      points.push(new THREE.Vector3(-width / 2, y, 0), new THREE.Vector3(width / 2, y, 0));
    }
    const geometry = new THREE.BufferGeometry().setFromPoints(points);
    return new THREE.LineSegments(
      geometry,
      new THREE.LineBasicMaterial({ color, transparent: true, opacity })
    );
  }

  function makeLine(x1, y1, x2, y2, color, opacity) {
    const geometry = new THREE.BufferGeometry().setFromPoints([
      new THREE.Vector3(x1, y1, 0),
      new THREE.Vector3(x2, y2, 0)
    ]);
    return new THREE.Line(
      geometry,
      new THREE.LineBasicMaterial({ color, transparent: true, opacity })
    );
  }

  function buildLoginArchive({ scene }) {
    const group = new THREE.Group();
    group.rotation.set(-0.72, 0.08, -0.06);
    scene.add(group);

    const desk = makePaper(7.4, 4.4, palette.deepGreen, 0.28, 0.028);
    desk.position.set(0, -0.24, -0.42);
    group.add(desk);

    const sheet = makePaper(3.9, 2.15, palette.paper, 0.38, 0.055);
    sheet.position.set(-0.72, 0.08, 0.02);
    sheet.rotation.z = -0.05;
    group.add(sheet);

    const sheetGrid = makeGrid(3.55, 1.75, 5, 5, palette.ink, 0.08);
    sheetGrid.position.copy(sheet.position);
    sheetGrid.position.z += 0.012;
    sheetGrid.rotation.copy(sheet.rotation);
    group.add(sheetGrid);

    for (let index = 0; index < 7; index += 1) {
      const mark = makeLine(-1.45, 0.62 - index * 0.24, 1.35 - index * 0.05, 0.62 - index * 0.24, palette.ink, 0.12);
      mark.position.copy(sheet.position);
      mark.position.z += 0.02;
      mark.rotation.copy(sheet.rotation);
      group.add(mark);
    }

    const badge = new THREE.Mesh(
      new THREE.TorusGeometry(0.56, 0.012, 8, 88),
      new THREE.MeshBasicMaterial({ color: palette.gold, transparent: true, opacity: 0.42 })
    );
    badge.position.set(1.45, -0.55, 0.08);
    badge.rotation.set(0, 0, 0.12);
    group.add(badge);

    const dust = addDust(scene, mobile ? 18 : 34, 7, 3.8, palette.gold, 0.16);
    return {
      animate(elapsed) {
        group.rotation.y = 0.08 + Math.sin(elapsed * 0.22) * 0.018;
        group.position.x = Math.sin(elapsed * 0.16) * 0.035;
        badge.rotation.z = 0.12 + Math.sin(elapsed * 0.18) * 0.08;
        dust.rotation.z = elapsed * 0.008;
      }
    };
  }

  function buildDossierDepth({ scene, host }) {
    const group = new THREE.Group();
    scene.add(group);
    const tone = host.dataset.threeTone || "student";
    const accent = tone === "admin" ? palette.rust : tone === "teacher" ? palette.gold : palette.teal;

    const architecture = makeGrid(5.8, 2.1, 8, 4, accent, 0.055);
    architecture.position.set(1.05, -0.03, -0.15);
    architecture.rotation.set(-0.05, -0.18, 0.03);
    group.add(architecture);

    const vellum = makePaper(2.8, 1.52, tone === "admin" ? palette.rust : palette.paper, 0.13, 0.025);
    vellum.position.set(1.72, -0.28, -0.08);
    vellum.rotation.set(-0.08, -0.2, 0.11);
    group.add(vellum);

    for (let index = 0; index < 6; index += 1) {
      const line = makeLine(-2.8, -0.88 + index * 0.34, 2.85, -0.68 + index * 0.34, accent, 0.065);
      group.add(line);
    }

    const dust = addDust(scene, mobile ? 10 : 22, 6.2, 2.2, accent, 0.09);
    return {
      animate(elapsed) {
        group.rotation.y = Math.sin(elapsed * 0.18) * 0.022;
        group.position.x = Math.sin(elapsed * 0.14) * 0.022;
        dust.rotation.z = elapsed * 0.006;
      }
    };
  }

  function buildStudentGpa({ scene }) {
    const group = new THREE.Group();
    group.position.set(1.55, 0.58, 0);
    scene.add(group);

    const ringMaterial = new THREE.MeshBasicMaterial({ color: palette.gold, transparent: true, opacity: 0.22 });
    [0.85, 1.18, 1.5].forEach(function (radius, index) {
      const ring = new THREE.Mesh(new THREE.TorusGeometry(radius, 0.015, 8, 96), ringMaterial.clone());
      ring.material.opacity = 0.2 - index * 0.035;
      ring.rotation.set(1.18, 0.18, 0.1 + index * 0.35);
      group.add(ring);
    });
    const pointer = new THREE.Mesh(
      new THREE.BoxGeometry(1.55, 0.035, 0.035),
      new THREE.MeshBasicMaterial({ color: palette.paper, transparent: true, opacity: 0.18 })
    );
    pointer.position.set(0.28, 0, 0.06);
    pointer.rotation.z = -0.24;
    group.add(pointer);

    return {
      animate(elapsed) {
        group.rotation.z = Math.sin(elapsed * 0.22) * 0.018;
        group.children.forEach(function (child, index) {
          child.rotation.z += 0.0008 * (index + 1);
        });
      }
    };
  }

  function buildCourseProgress({ scene }) {
    const group = new THREE.Group();
    scene.add(group);
    for (let index = 0; index < 8; index += 1) {
      const plane = makePaper(0.36, 1.6 - index * 0.06, index % 2 ? palette.teal : palette.gold, 0.045 + index * 0.004);
      plane.position.set(-2.5 + index * 0.72, -0.26 + Math.sin(index) * 0.18, -0.7 + index * 0.05);
      plane.rotation.set(-0.44, 0.08, -0.08);
      group.add(plane);
    }
    return {
      animate(elapsed) {
        group.position.x = Math.sin(elapsed * 0.16) * 0.025;
        group.rotation.y = Math.sin(elapsed * 0.2) * 0.02;
      }
    };
  }

  function buildTeacherWorkbench({ scene }) {
    const group = new THREE.Group();
    scene.add(group);
    for (let index = 0; index < 6; index += 1) {
      const folder = makePaper(1.15, 0.72, index % 2 ? palette.paper : palette.gold, index % 2 ? 0.07 : 0.085);
      folder.position.set(-2.4 + index * 0.72, -0.3 + index * 0.12, -0.6 + index * 0.08);
      folder.rotation.set(-0.42, 0.12, -0.16 + index * 0.045);
      group.add(folder);
    }
    return {
      animate(elapsed) {
        group.rotation.y = Math.sin(elapsed * 0.18) * 0.025;
        group.position.y = Math.sin(elapsed * 0.24) * 0.016;
      }
    };
  }

  function buildAdminArchive({ scene }) {
    const group = new THREE.Group();
    scene.add(group);
    for (let row = 0; row < 2; row += 1) {
      for (let column = 0; column < 5; column += 1) {
        const cell = makePaper(0.46, 0.5, column % 2 ? palette.teal : palette.gold, 0.07);
        cell.position.set(-2.3 + column * 0.58, 0.35 - row * 0.7, -0.4 + column * 0.03);
        cell.rotation.set(-0.18, 0.12, 0);
        group.add(cell);
      }
    }
    return {
      animate(elapsed) {
        group.rotation.y = Math.sin(elapsed * 0.18) * 0.018;
      }
    };
  }

  function buildAdminModules({ scene }) {
    const group = new THREE.Group();
    scene.add(group);
    [0, 1, 2, 3].forEach(function (index) {
      const ring = new THREE.Mesh(
        new THREE.TorusGeometry(0.32 + index * 0.18, 0.012, 8, 64),
        new THREE.MeshBasicMaterial({ color: index % 2 ? palette.teal : palette.gold, transparent: true, opacity: 0.12 })
      );
      ring.position.set(-0.35 + index * 0.32, 0.08 - index * 0.06, 0);
      ring.rotation.set(0.95, 0.2, index * 0.7);
      group.add(ring);
    });
    return {
      animate(elapsed) {
        group.children.forEach(function (child, index) {
          child.rotation.z = elapsed * (0.018 + index * 0.006);
        });
      }
    };
  }

  function enableDossierParallax() {
    if (mobile || reducedMotion) return;
    document.querySelectorAll("[data-three-scene='dossier']").forEach(function (card) {
      card.classList.add("dossier-parallax");
      card.addEventListener("pointermove", function (event) {
        const rect = card.getBoundingClientRect();
        const x = (event.clientX - rect.left) / rect.width - 0.5;
        const y = (event.clientY - rect.top) / rect.height - 0.5;
        card.style.setProperty("--dossier-tilt-x", (-y * 4).toFixed(2) + "deg");
        card.style.setProperty("--dossier-tilt-y", (x * 5).toFixed(2) + "deg");
        card.style.setProperty("--dossier-shift-x", (x * 14).toFixed(2) + "px");
        card.style.setProperty("--dossier-shift-y", (y * 10).toFixed(2) + "px");
      });
      card.addEventListener("pointerleave", function () {
        card.style.removeProperty("--dossier-tilt-x");
        card.style.removeProperty("--dossier-tilt-y");
        card.style.removeProperty("--dossier-shift-x");
        card.style.removeProperty("--dossier-shift-y");
      });
    });
  }

  const builders = {
    "login-archive": buildLoginArchive,
    "dossier": buildDossierDepth,
    "student-gpa": buildStudentGpa,
    "course-progress": buildCourseProgress,
    "teacher-workbench": buildTeacherWorkbench,
    "admin-archive": buildAdminArchive,
    "admin-modules": buildAdminModules
  };

  document.querySelectorAll("[data-three-scene]").forEach(function (host) {
    const builder = builders[host.dataset.threeScene];
    if (builder) createMountedScene(host, builder);
  });
  enableDossierParallax();
})();
