/**
 * @license
 * SPDX-License-Identifier: Apache-2.0
 */

import React, { useEffect, useRef } from "react";
import * as THREE from "three";
import { SessionState, AiraEmotion, InteractionMode } from "../types";

interface ParticleOrbSceneProps {
  state: SessionState;
  emotion?: AiraEmotion;
  userVolume: number;
  airaVolume: number;
  isMicActive: boolean;
  mode?: InteractionMode;
}

export const ParticleOrbScene: React.FC<ParticleOrbSceneProps> = ({
  state,
  userVolume,
  airaVolume,
  isMicActive,
  mode = "ASSISTANT",
}) => {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const stateRef = useRef(state);
  const volumesRef = useRef({ user: 0, aira: 0, isMic: isMicActive });
  const modeRef = useRef(mode);

  // Keep references fresh without tearing down WebGL on each state change
  useEffect(() => {
    stateRef.current = state;
  }, [state]);

  useEffect(() => {
    volumesRef.current = { user: userVolume, aira: airaVolume, isMic: isMicActive };
  }, [userVolume, airaVolume, isMicActive]);

  useEffect(() => {
    modeRef.current = mode;
  }, [mode]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    let isDisposed = false;
    let animationFrameId: number;

    const prefersReducedMotion =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    // 1. Scene, Camera, Renderer Setup
    const scene = new THREE.Scene();

    const parent = canvas.parentElement;
    const width = parent?.clientWidth || window.innerWidth;
    const height = parent?.clientHeight || window.innerHeight;

    // FOV 45 with camera distance 5.8 gives visible height of ~4.8 world units.
    // An orb of radius 0.95 (diameter 1.90) takes ~39% of viewport height (~340px on an 880px desktop window).
    const camera = new THREE.PerspectiveCamera(45, width / height, 0.1, 50);
    camera.position.set(0, 0, 5.8);

    const renderer = new THREE.WebGLRenderer({
      canvas,
      antialias: true,
      alpha: true,
      powerPreference: "high-performance",
    });
    renderer.setSize(width, height);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setClearColor(0x000000, 0); // Transparent canvas, pure dark page background

    // 2. Geometry: Volumetric Swirling Ribbons on a 3D Sphere
    // 9,600 particles for crisp, individual starry particles with zero overexposure
    const PARTICLE_COUNT = 9600;
    const positions = new Float32Array(PARTICLE_COUNT * 3);
    const seeds = new Float32Array(PARTICLE_COUNT * 3); // [ribbonIdx, progress, jitter]
    const sizes = new Float32Array(PARTICLE_COUNT);

    const NUM_RIBBONS = 8;
    const ORB_RADIUS = 0.95; // Exact radius to keep desktop diameter at ~340px

    for (let i = 0; i < PARTICLE_COUNT; i++) {
      const isRibbon = i < PARTICLE_COUNT * 0.85;

      if (isRibbon) {
        const ribbonIdx = i % NUM_RIBBONS;
        const ribbonProgress =
          Math.floor(i / NUM_RIBBONS) / ((PARTICLE_COUNT * 0.85) / NUM_RIBBONS);

        // Latitude angle
        const phi = (ribbonProgress - 0.5) * Math.PI * 0.88;
        const ribbonOffset = (ribbonIdx / NUM_RIBBONS) * Math.PI * 2.0;

        // Spiral wrapping
        const spiralTurns = 1.6 + (ribbonIdx % 3) * 0.35;
        const theta = ribbonProgress * Math.PI * 2.0 * spiralTurns + ribbonOffset;

        // Controlled dispersion around the ribbon sheet
        const lateralSpread = (Math.random() - 0.5) * 0.16;
        const radialSpread = (Math.random() - 0.5) * 0.14;

        const r = ORB_RADIUS + radialSpread;
        const x = r * Math.cos(phi + lateralSpread * 0.3) * Math.sin(theta + lateralSpread);
        const y = r * Math.sin(phi + lateralSpread * 0.4);
        const z = r * Math.cos(phi + lateralSpread * 0.3) * Math.cos(theta + lateralSpread);

        positions[i * 3] = x;
        positions[i * 3 + 1] = y;
        positions[i * 3 + 2] = z;

        seeds[i * 3] = ribbonIdx;
        seeds[i * 3 + 1] = ribbonProgress;
        seeds[i * 3 + 2] = Math.random();

        // Varied particle sizes: mostly delicate dots, some slightly larger nodes
        sizes[i] = Math.random() < 0.1 ? 3.2 : Math.random() < 0.4 ? 2.2 : 1.5;
      } else {
        // Nucleus volume and outer aura dust
        const isInner = Math.random() < 0.7;
        const u = Math.random();
        const v = Math.random();
        const theta = u * 2.0 * Math.PI;
        const phi = Math.acos(2.0 * v - 1.0);

        const r = isInner
          ? Math.cbrt(Math.random()) * ORB_RADIUS * 0.65
          : ORB_RADIUS + 0.12 + Math.random() * 0.32;

        const sinPhi = Math.sin(phi);
        positions[i * 3] = r * sinPhi * Math.cos(theta);
        positions[i * 3 + 1] = r * sinPhi * Math.sin(theta);
        positions[i * 3 + 2] = r * Math.cos(phi);

        seeds[i * 3] = -1.0;
        seeds[i * 3 + 1] = Math.random();
        seeds[i * 3 + 2] = Math.random();

        sizes[i] = isInner ? 1.4 + Math.random() * 0.8 : 1.2 + Math.random() * 0.9;
      }
    }

    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    geometry.setAttribute("aSeed", new THREE.BufferAttribute(seeds, 3));
    geometry.setAttribute("aSize", new THREE.BufferAttribute(sizes, 1));

    // 3. Shaders with Precise Particle Sizing, Calibrated Alpha & Saturated Colors
    const vertexShader = `
      uniform float uTime;
      uniform float uAudioVolume;
      uniform float uState;
      uniform float uSpeedMultiplier;
      uniform vec3 uColorPrimary;
      uniform vec3 uColorSecondary;
      uniform vec3 uColorAccent;

      attribute vec3 aSeed;
      attribute float aSize;

      varying vec3 vColor;
      varying float vAlpha;

      void main() {
        vec3 pos = position;
        float ribbonIdx = aSeed.x;
        float ribbonProg = aSeed.y;
        float jitter = aSeed.z;

        float distFromOrigin = length(pos);
        vec3 normalDir = distFromOrigin > 0.001 ? normalize(pos) : vec3(0.0, 1.0, 0.0);

        // Subtle organic breathing
        float breathing = sin(uTime * 1.3 + ribbonProg * 3.1415) * 0.015;

        // Harmonic traveling surface waves
        float wave = sin(pos.y * 4.0 + uTime * 2.2 * uSpeedMultiplier + ribbonIdx * 0.8) * 0.035
                   + cos(pos.x * 4.5 - uTime * 1.8 * uSpeedMultiplier + jitter * 6.28) * 0.025;

        // Audio reactivity: radial crests during speech / listening
        float audioDisp = 0.0;
        if (uAudioVolume > 0.01) {
          float audioFreq = sin(pos.y * 6.0 + pos.x * 5.0 + uTime * 7.0);
          audioDisp = uAudioVolume * (0.08 + 0.06 * audioFreq);
        }

        pos += normalDir * (breathing + wave + audioDisp);

        // Dynamic ribbon twist around inclined axis
        vec3 tiltAxis = normalize(vec3(0.28, 1.0, 0.18));
        float spinSpeed = (0.22 + ribbonIdx * 0.015) * uSpeedMultiplier;
        if (uState > 1.5 && uState < 2.5) {
          spinSpeed *= 2.5; // Thinking accelerated swirl
        }

        float angle = uTime * spinSpeed + ribbonIdx * 0.785;
        float c = cos(angle);
        float s = sin(angle);
        pos = mix(dot(tiltAxis, pos) * tiltAxis, pos, c) + cross(tiltAxis, pos) * s;

        // Subtle global precession
        float gAngle = uTime * 0.08;
        float gc = cos(gAngle);
        float gs = sin(gAngle);
        pos.xz = mat2(gc, -gs, gs, gc) * pos.xz;

        vec4 mvPosition = modelViewMatrix * vec4(pos, 1.0);
        gl_Position = projectionMatrix * mvPosition;

        // Point size attenuation: strictly limited to 2.0 - 5.5 pixels
        // Camera distance is ~5.8, so 15.0 / 5.8 ≈ 2.6 multiplier.
        float pSize = aSize * (15.0 / -mvPosition.z);
        if (uAudioVolume > 0.02) {
          pSize *= (1.0 + uAudioVolume * 0.35);
        }
        gl_PointSize = clamp(pSize, 1.8, 5.5);

        // Color computation: vivid electric cyan and magenta gradient
        float mixRatio = fract(ribbonIdx * 0.28 + ribbonProg * 0.7 + jitter * 0.15);
        vec3 col = mix(uColorPrimary, uColorSecondary, mixRatio);

        // Highlight nodes on crests
        if (jitter < 0.12 || uAudioVolume > 0.2) {
          col = mix(col, uColorAccent, 0.4);
        }

        vColor = col;

        // Depth alpha to soften back particles and maintain clean 3D depth
        float depthFactor = clamp((-mvPosition.z - 4.2) / 3.0, 0.35, 1.0);
        vAlpha = depthFactor;
      }
    `;

    const fragmentShader = `
      varying vec3 vColor;
      varying float vAlpha;

      void main() {
        vec2 coord = gl_PointCoord - vec2(0.5);
        float dist = length(coord);
        if (dist > 0.5) discard;

        // Crisp antialiased circular particle with soft edge
        float circle = smoothstep(0.5, 0.12, dist);

        // Rich core with fine pinprick highlight in the exact center
        vec3 finalColor = vColor;
        if (dist < 0.18) {
          finalColor = mix(finalColor, vec3(1.0), (1.0 - dist / 0.18) * 0.75);
        }

        // Calibrated opacity to avoid overexposure with additive blending
        float alpha = circle * vAlpha * 0.65;
        gl_FragColor = vec4(finalColor, alpha);
      }
    `;

    // Mode-specific color palettes
    const modePalettes: Record<InteractionMode, { primary: THREE.Color; secondary: THREE.Color; accent: THREE.Color }> = {
      ASSISTANT: {
        primary: new THREE.Color(0x00e5ff),   // Electric Cyan
        secondary: new THREE.Color(0xd946ef), // Vivid Magenta
        accent: new THREE.Color(0xffffff),    // Luminous White
      },
      FRIEND: {
        primary: new THREE.Color(0x06b6d4),   // Cyan
        secondary: new THREE.Color(0x10b981), // Emerald
        accent: new THREE.Color(0xfef08a),    // Soft Yellow
      },
      GIRLFRIEND: {
        primary: new THREE.Color(0xf43f5e),   // Warm Rose
        secondary: new THREE.Color(0xa855f7), // Purple
        accent: new THREE.Color(0xffe4e6),    // Blush White
      },
      PROFESSIONAL: {
        primary: new THREE.Color(0x0ea5e9),   // Ice Blue
        secondary: new THREE.Color(0x6366f1), // Royal Indigo
        accent: new THREE.Color(0xffffff),    // Laser White
      },
      CUSTOM: {
        primary: new THREE.Color(0xd946ef),   // Fuchsia
        secondary: new THREE.Color(0x06b6d4), // Cyan
        accent: new THREE.Color(0xffffff),    // White
      },
      CREATOR: {
        primary: new THREE.Color(0xf59e0b),   // Radiant Amber Gold
        secondary: new THREE.Color(0x00e5ff), // Electric Cyan
        accent: new THREE.Color(0xffffff),    // Luminous White
      },
    };

    const initialPal = modePalettes[modeRef.current] || modePalettes.ASSISTANT;

    const orbMaterial = new THREE.ShaderMaterial({
      vertexShader,
      fragmentShader,
      uniforms: {
        uTime: { value: 0 },
        uAudioVolume: { value: 0 },
        uState: { value: 0 },
        uSpeedMultiplier: { value: 1.0 },
        uColorPrimary: { value: initialPal.primary.clone() },
        uColorSecondary: { value: initialPal.secondary.clone() },
        uColorAccent: { value: initialPal.accent.clone() },
      },
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });

    const particleOrb = new THREE.Points(geometry, orbMaterial);
    scene.add(particleOrb);

    // 4. Pointer Parallax Interaction
    let targetRotationX = 0;
    let targetRotationY = 0;
    let currentRotationX = 0;
    let currentRotationY = 0;

    const handlePointerMove = (e: MouseEvent | TouchEvent) => {
      let clientX = 0;
      let clientY = 0;
      if ("touches" in e && e.touches.length > 0) {
        clientX = e.touches[0].clientX;
        clientY = e.touches[0].clientY;
      } else if ("clientX" in e) {
        clientX = (e as MouseEvent).clientX;
        clientY = (e as MouseEvent).clientY;
      }
      const normX = (clientX / window.innerWidth) * 2 - 1;
      const normY = -(clientY / window.innerHeight) * 2 + 1;
      targetRotationY = normX * 0.28;
      targetRotationX = -normY * 0.2;
    };

    window.addEventListener("mousemove", handlePointerMove, { passive: true });
    window.addEventListener("touchmove", handlePointerMove, { passive: true });

    // 5. Window Resize Handler
    const handleResize = () => {
      if (isDisposed || !canvas) return;
      const p = canvas.parentElement;
      const newWidth = p?.clientWidth || window.innerWidth;
      const newHeight = p?.clientHeight || window.innerHeight;
      camera.aspect = newWidth / newHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(newWidth, newHeight);
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    };

    window.addEventListener("resize", handleResize);

    // 6. Smooth 60 FPS Render Loop
    let smoothedVolume = 0;
    let currentSpeed = 1.0;

    const stateToFloat = (s: SessionState): number => {
      switch (s) {
        case "LISTENING":
          return 1.0;
        case "THINKING":
          return 2.0;
        case "SPEAKING":
          return 3.0;
        case "INTERRUPTED":
          return 4.0;
        default:
          return 0.0;
      }
    };

    const animate = (currentTime: number) => {
      if (isDisposed) return;

      const currentState = stateRef.current;
      const { user, aira } = volumesRef.current;

      // Extract real audio input
      let rawAudio = 0;
      if (currentState === "SPEAKING") {
        rawAudio = Math.min(aira * 1.2, 1.0);
      } else if (currentState === "LISTENING") {
        rawAudio = Math.min(user * 0.7, 0.6);
      } else if (currentState === "INTERRUPTED") {
        rawAudio = 0;
      }

      // Smooth volume with fast attack, gentle release
      const smoothingFactor = rawAudio > smoothedVolume ? 0.3 : 0.08;
      smoothedVolume += (rawAudio - smoothedVolume) * smoothingFactor;

      // Dynamic speed
      let targetSpeed = 0.75;
      if (currentState === "THINKING") targetSpeed = 2.2;
      else if (currentState === "SPEAKING") targetSpeed = 1.25 + smoothedVolume * 0.6;
      else if (currentState === "LISTENING") targetSpeed = 0.95;

      if (prefersReducedMotion) targetSpeed = 0.2;
      currentSpeed += (targetSpeed - currentSpeed) * 0.08;

      // Parallax damping
      currentRotationX += (targetRotationX - currentRotationX) * 0.06;
      currentRotationY += (targetRotationY - currentRotationY) * 0.06;

      particleOrb.rotation.x = currentRotationX;
      particleOrb.rotation.y = currentRotationY;

      // Subtle scale pulse on the orb proportional to voice amplitude
      const scaleVal = 1.0 + smoothedVolume * 0.09;
      particleOrb.scale.set(scaleVal, scaleVal, scaleVal);

      // Uniform updates
      const timeVal = currentTime * 0.001;
      orbMaterial.uniforms.uTime.value = timeVal;
      orbMaterial.uniforms.uAudioVolume.value = smoothedVolume;
      orbMaterial.uniforms.uState.value = stateToFloat(currentState);
      orbMaterial.uniforms.uSpeedMultiplier.value = currentSpeed;

      // Color lerp when user changes interaction mode
      const pal = modePalettes[modeRef.current] || modePalettes.ASSISTANT;
      orbMaterial.uniforms.uColorPrimary.value.lerp(pal.primary, 0.04);
      orbMaterial.uniforms.uColorSecondary.value.lerp(pal.secondary, 0.04);
      orbMaterial.uniforms.uColorAccent.value.lerp(pal.accent, 0.04);

      renderer.render(scene, camera);
      animationFrameId = requestAnimationFrame(animate);
    };

    animationFrameId = requestAnimationFrame(animate);

    // 7. Cleanup & GPU Disposal
    return () => {
      isDisposed = true;
      cancelAnimationFrame(animationFrameId);
      window.removeEventListener("mousemove", handlePointerMove);
      window.removeEventListener("touchmove", handlePointerMove);
      window.removeEventListener("resize", handleResize);

      geometry.dispose();
      orbMaterial.dispose();
      renderer.dispose();
    };
  }, []);

  return (
    <div className="absolute inset-0 w-full h-full flex items-center justify-center pointer-events-none overflow-hidden select-none">
      <canvas
        ref={canvasRef}
        className="w-full h-full block pointer-events-auto cursor-grab active:cursor-grabbing"
        style={{ touchAction: "none" }}
      />
    </div>
  );
};
