import { ALLOWED_UPLOAD_EXTENSIONS, MAX_UPLOAD_SIZE_BYTES } from "../data/navigation";
import type { AttachedFileItem } from "../types/app";

export interface FileValidationResult {
  accepted: AttachedFileItem[];
  rejected: Array<{ name: string; reason: string }>;
}

export function getFileExtension(filename: string): string {
  const index = filename.lastIndexOf(".");
  if (index < 0) return "";
  return filename.slice(index).toLowerCase();
}

export function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function validateSelectedFiles(
  fileList: FileList | File[],
  allowedExtensions: string[] = ALLOWED_UPLOAD_EXTENSIONS,
  maxBytes: number = MAX_UPLOAD_SIZE_BYTES
): FileValidationResult {
  const files = Array.from(fileList);
  const accepted: AttachedFileItem[] = [];
  const rejected: Array<{ name: string; reason: string }> = [];

  for (const file of files) {
    const ext = getFileExtension(file.name);
    if (!allowedExtensions.includes(ext)) {
      rejected.push({
        name: file.name,
        reason: `Unsupported file type (${ext || "unknown"}).`,
      });
      continue;
    }
    if (file.size === 0) {
      rejected.push({ name: file.name, reason: "File is empty." });
      continue;
    }
    if (file.size > maxBytes) {
      rejected.push({
        name: file.name,
        reason: `Exceeds ${formatFileSize(maxBytes)} limit.`,
      });
      continue;
    }
    accepted.push({
      id: crypto.randomUUID(),
      file,
      name: file.name,
      sizeBytes: file.size,
      extension: ext,
      mimeType: file.type || "application/octet-stream",
      addedAt: new Date().toISOString(),
    });
  }

  return { accepted, rejected };
}
