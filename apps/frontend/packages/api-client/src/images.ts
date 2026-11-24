export const MAX_IMAGE_BYTES = 5 * 1024 * 1024;

export function imageMime(bytes: Uint8Array): "image/jpeg" | "image/png" | null {
  if (bytes.length < 1 || bytes.length > MAX_IMAGE_BYTES) {
    return null;
  }
  if (bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff) {
    return "image/jpeg";
  }
  const png = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];

  return png.every((value, index) => bytes[index] === value) ? "image/png" : null;
}
