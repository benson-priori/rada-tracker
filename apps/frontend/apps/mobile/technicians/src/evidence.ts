import { ApiError, imageMime, MAX_IMAGE_BYTES } from "@rada/api-client";
import type { createInstallOperations } from "@rada/install";
import { File } from "expo-file-system";
import * as ImagePicker from "expo-image-picker";
type Operations = ReturnType<typeof createInstallOperations>;

export async function captureEvidence(
  operations: Operations,
  jobId: string,
  kind: "before" | "after",
) {
  const permission = await ImagePicker.requestCameraPermissionsAsync();
  if (!permission.granted) {
    throw new ApiError(400, "camera_permission_required");
  }
  const result = await ImagePicker.launchCameraAsync({
    mediaTypes: ["images"],
    quality: 0.65,
    exif: false,
    base64: false,
  });
  const asset = result.canceled ? null : result.assets[0];
  if (!asset) {
    return;
  }
  if (!asset.uri.startsWith("file://")) {
    throw new ApiError(400, "invalid_image");
  }
  const file = new File(asset.uri);
  let uploadFailure: { error: unknown } | null = null;
  try {
    if (file.size <= 0 || file.size > MAX_IMAGE_BYTES) {
      throw new ApiError(400, "invalid_image");
    }
    const mime = imageMime(new Uint8Array(await file.slice(0, 8).arrayBuffer()));
    if (!mime) {
      throw new ApiError(400, "invalid_image");
    }
    const form = new FormData();
    form.append(
      "file",
      file.slice(0, file.size, mime),
      `${kind}.${mime === "image/png" ? "png" : "jpg"}`,
    );
    await operations.uploadPhoto(jobId, form, kind);
  } catch (error) {
    uploadFailure = { error };
  }
  try {
    if (file.exists) {
      file.delete();
    }
  } catch {
    throw new ApiError(503, "evidence_cleanup_failed", null, "unknown");
  }
  if (uploadFailure) {
    throw uploadFailure.error;
  }
}
