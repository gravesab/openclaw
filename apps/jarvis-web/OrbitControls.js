// Local UMD orbit control. three@0.160.0 does not publish examples/js/controls/OrbitControls.js.
(function (root) {
  var THREE = root && root.THREE;
  if (!THREE || typeof THREE.Vector3 !== "function") return;

  var ROTATE = 0;
  var PAN = 1;
  var NONE = -1;

  function clamp(value, min, max) {
    return Math.max(min, Math.min(max, value));
  }

  function OrbitControls(camera, domElement) {
    this.camera = camera;
    this.domElement = domElement || null;
    this.target = new THREE.Vector3(0, 0, 0);
    this.enableDamping = false;
    this.dampingFactor = 0.05;
    this.minDistance = 0;
    this.maxDistance = Infinity;
    this.enablePan = true;
    this.enableZoom = true;
    this.enableRotate = true;
    this.rotateSpeed = 1;

    var spherical = { theta: 0, phi: Math.PI / 2, radius: 1 };
    var rotateDelta = { theta: 0, phi: 0 };
    var panOffset = { x: 0, y: 0, z: 0 };
    var zoomAccum = 0;
    var state = NONE;
    var pointers = {};
    var sawPointer = false;
    var self = this;

    function offsetFromCamera() {
      return {
        x: camera.position.x - self.target.x,
        y: camera.position.y - self.target.y,
        z: camera.position.z - self.target.z,
      };
    }

    function readSpherical() {
      var offset = offsetFromCamera();
      var radius = Math.hypot(offset.x, offset.y, offset.z) || 1;
      spherical.radius = radius;
      spherical.phi = Math.acos(clamp(offset.y / radius, -1, 1));
      spherical.theta = Math.atan2(offset.x, offset.z);
    }

    function elementSize() {
      var el = self.domElement;
      var width = 800;
      var height = 600;
      if (!el) return { width: width, height: height };
      if (el.clientWidth) width = el.clientWidth;
      if (el.clientHeight) height = el.clientHeight;
      if (typeof el.getBoundingClientRect === "function") {
        var rect = el.getBoundingClientRect();
        if (rect.width) width = rect.width;
        if (rect.height) height = rect.height;
      }
      return { width: width, height: height };
    }

    function rotateBy(dx, dy) {
      if (!self.enableRotate) return;
      var size = elementSize();
      rotateDelta.theta -= (2 * Math.PI * dx / size.width) * self.rotateSpeed;
      rotateDelta.phi -= (2 * Math.PI * dy / size.height) * self.rotateSpeed;
    }

    function panBy(dx, dy) {
      if (!self.enablePan) return;
      var offset = offsetFromCamera();
      var len = Math.hypot(offset.x, offset.y, offset.z) || 1;
      var rx = -offset.z;
      var ry = 0;
      var rz = offset.x;
      var rlen = Math.hypot(rx, ry, rz);
      if (rlen < 1e-6) {
        rx = 1;
        ry = 0;
        rz = 0;
      } else {
        rx /= rlen;
        ry /= rlen;
        rz /= rlen;
      }
      var ux = ry * offset.z - rz * offset.y;
      var uy = rz * offset.x - rx * offset.z;
      var uz = rx * offset.y - ry * offset.x;
      var ulen = Math.hypot(ux, uy, uz) || 1;
      ux /= ulen;
      uy /= ulen;
      uz /= ulen;
      var floor = self.minDistance > 0 ? self.minDistance : 1;
      var factor = Math.max(len, floor) * 0.002;
      panOffset.x += (-dx * rx + dy * ux) * factor;
      panOffset.y += (-dx * ry + dy * uy) * factor;
      panOffset.z += (-dx * rz + dy * uz) * factor;
    }

    function zoomBy(deltaY) {
      if (!self.enableZoom || !deltaY) return;
      zoomAccum += deltaY;
    }

    function pointerIdOf(event) {
      return !event || event.pointerId == null ? 1 : event.pointerId;
    }

    function beginDrag(event) {
      if (!event) return;
      var button = event.button || 0;
      var pan = button === 2 || event.shiftKey === true;
      var rotate = button === 0 && event.shiftKey !== true;
      if (!pan && !rotate) return;
      state = pan ? PAN : ROTATE;
      pointers[pointerIdOf(event)] = { x: event.clientX || 0, y: event.clientY || 0 };
      if (self.domElement && typeof self.domElement.setPointerCapture === "function" && event.pointerId != null) {
        try { self.domElement.setPointerCapture(event.pointerId); } catch (err) { /* already captured */ }
      }
    }

    function onPointerDown(event) {
      if (!event) return;
      sawPointer = true;
      beginDrag(event);
    }

    function onPointerMove(event) {
      if (state === NONE || !event) return;
      var id = pointerIdOf(event);
      var prev = pointers[id];
      if (!prev) return;
      var x = event.clientX || 0;
      var y = event.clientY || 0;
      var dx = x - prev.x;
      var dy = y - prev.y;
      prev.x = x;
      prev.y = y;
      if (state === PAN) panBy(dx, dy);
      else rotateBy(dx, dy);
    }

    function onPointerUp(event) {
      delete pointers[pointerIdOf(event)];
      state = NONE;
      if (self.domElement && typeof self.domElement.releasePointerCapture === "function" && event && event.pointerId != null) {
        try { self.domElement.releasePointerCapture(event.pointerId); } catch (err) { /* not captured */ }
      }
    }

    function onMouseDown(event) {
      if (sawPointer) return;
      beginDrag(event);
    }

    function onMouseMove(event) {
      if (sawPointer) return;
      onPointerMove(event);
    }

    function onMouseUp(event) {
      if (sawPointer) return;
      onPointerUp(event);
    }

    function onWheel(event) {
      if (event && typeof event.preventDefault === "function") event.preventDefault();
      zoomBy(event ? event.deltaY || 0 : 0);
    }

    function onContextMenu(event) {
      if (event && typeof event.preventDefault === "function") event.preventDefault();
    }

    if (domElement && typeof domElement.addEventListener === "function") {
      domElement.addEventListener("pointerdown", onPointerDown);
      domElement.addEventListener("pointermove", onPointerMove);
      domElement.addEventListener("pointerup", onPointerUp);
      domElement.addEventListener("pointercancel", onPointerUp);
      domElement.addEventListener("mousedown", onMouseDown);
      domElement.addEventListener("mousemove", onMouseMove);
      domElement.addEventListener("mouseup", onMouseUp);
      domElement.addEventListener("contextmenu", onContextMenu);
      try {
        domElement.addEventListener("wheel", onWheel, { passive: false });
      } catch (err) {
        domElement.addEventListener("wheel", onWheel);
      }
      if (domElement.style) domElement.style.touchAction = "none";
    }

    readSpherical();

    this.update = function () {
      var damp = self.enableDamping ? self.dampingFactor : 1;
      if (!(damp > 0)) damp = 1;
      if (damp > 1) damp = 1;
      spherical.theta += rotateDelta.theta * damp;
      spherical.phi += rotateDelta.phi * damp;
      if (self.enableDamping) {
        rotateDelta.theta *= (1 - damp);
        rotateDelta.phi *= (1 - damp);
      } else {
        rotateDelta.theta = 0;
        rotateDelta.phi = 0;
      }
      var zoomApplied = self.enableDamping ? zoomAccum * damp : zoomAccum;
      spherical.radius *= Math.exp(zoomApplied * 0.0015);
      zoomAccum = self.enableDamping ? zoomAccum - zoomApplied : 0;
      var minD = self.minDistance > 0 ? self.minDistance : 0.01;
      var maxD = self.maxDistance > minD ? self.maxDistance : Infinity;
      if (spherical.radius < minD) spherical.radius = minD;
      if (spherical.radius > maxD) spherical.radius = maxD;
      if (spherical.phi < 0.01) spherical.phi = 0.01;
      if (spherical.phi > Math.PI - 0.01) spherical.phi = Math.PI - 0.01;
      self.target.x += panOffset.x * damp;
      self.target.y += panOffset.y * damp;
      self.target.z += panOffset.z * damp;
      if (self.enableDamping) {
        panOffset.x *= (1 - damp);
        panOffset.y *= (1 - damp);
        panOffset.z *= (1 - damp);
      } else {
        panOffset.x = 0;
        panOffset.y = 0;
        panOffset.z = 0;
      }
      var sinPhi = Math.sin(spherical.phi);
      camera.position.set(
        self.target.x + spherical.radius * sinPhi * Math.sin(spherical.theta),
        self.target.y + spherical.radius * Math.cos(spherical.phi),
        self.target.z + spherical.radius * sinPhi * Math.cos(spherical.theta)
      );
      if (typeof camera.lookAt === "function") camera.lookAt(self.target);
    };
  }

  THREE.OrbitControls = OrbitControls;
})(typeof window !== "undefined" ? window : globalThis);
