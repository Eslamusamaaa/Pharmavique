// Browsers without their own barcode reader (every iPhone) use a wasm one, which comes with
// expo-camera. The built website serves that file itself (scripts/build-web.mjs); the development
// server lets the package fetch it. It must be told before the camera reads its first picture.
export async function prepareCodeReader(): Promise<void> {
  if (__DEV__ || 'BarcodeDetector' in globalThis) return;
  const { setZXingModuleOverrides } = await import('barcode-detector/ponyfill');
  setZXingModuleOverrides({
    locateFile: (path: string, prefix: string) => (path.endsWith('.wasm') ? '/zxing_reader.wasm' : prefix + path),
  });
}
