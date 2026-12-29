// These must match the backend: ALLOWED_MIME_TYPES in backend/app/api/uploads.py and
// max_file_size_mb in backend/app/core/config.py. tests/unit/uploadLimits.test.ts checks this.
export const ACCEPTED_MIME_TYPES = ['image/jpeg', 'image/png', 'image/webp', 'video/mp4'];
export const MAX_FILE_SIZE_MB = 100;

export const LIMITS_TEXT = `Supports JPG, PNG, WEBP, MP4 (up to ${MAX_FILE_SIZE_MB}MB)`;

/** Why the backend would refuse this file, or null if it may be sent. */
export function findUploadProblem(file: Pick<File, 'type' | 'size'>): string | null {
  if (!ACCEPTED_MIME_TYPES.includes(file.type)) {
    return 'Unsupported file format. Please upload a JPG, PNG or WEBP image, or an MP4 video.';
  }
  if (file.size === 0) return 'This file is empty.';
  if (file.size > MAX_FILE_SIZE_MB * 1024 * 1024) {
    return `This file is too large. The limit is ${MAX_FILE_SIZE_MB}MB.`;
  }
  return null;
}
