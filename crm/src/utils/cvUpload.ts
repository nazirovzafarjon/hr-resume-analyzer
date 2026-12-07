/**
 * Client-side checks for HR CV uploads. They mirror the server's limits
 * (`backend/app/services/cv_upload.py`); the server still checks the file's
 * content, so these only save a pointless upload.
 */

export const CV_MAX_BYTES = 10 * 1024 * 1024;
const CV_EXTENSIONS = [".pdf", ".docx", ".doc", ".txt"];
export const CV_ACCEPT = [
  ...CV_EXTENSIONS,
  "application/pdf",
  "application/msword",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  "text/plain",
].join(",");

/** Client-side check before uploading (the server checks the content again). */
export function cvFileProblem(file: File): "fileType" | "fileSize" | null {
  const name = file.name.toLowerCase();
  if (!CV_EXTENSIONS.some((ext) => name.endsWith(ext))) return "fileType";
  if (file.size > CV_MAX_BYTES) return "fileSize";
  return null;
}
