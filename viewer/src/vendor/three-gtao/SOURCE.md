# three.js ambient occlusion pass

three 0.188 removed `GTAOPass` (mrdoob/three.js#36077); its successor, `GTAONode`, needs three's
`WebGPURenderer`, and the layout view renders with `WebGLRenderer`. These are the last released
files. They can go once the layout view moves to `WebGPURenderer`.

- Source: npm `three` 0.187.0, `examples/jsm/postprocessing/GTAOPass.js`, `examples/jsm/shaders/GTAOShader.js`
  and `examples/jsm/shaders/PoissonDenoiseShader.js`; the types `GTAOPass.d.ts` from npm
  `@types/three` 0.187.0.
- Licence: MIT. Copyright: three.js authors (`LICENSE`); the types, Microsoft Corporation
  (`LICENSE-types`).
- Modified: only the import paths.
