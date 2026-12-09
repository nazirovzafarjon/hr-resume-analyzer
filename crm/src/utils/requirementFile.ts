/**
 * Vacancy requirement files: what the job form accepts before uploading.
 *
 * The server checks every file again by its bytes (`POST /jobs/requirement-file`);
 * this only saves a round trip for the obvious cases and picks the waiting
 * message (images and scans are read by OCR, which takes longer).
 */

export const REQUIREMENT_FILE_MAX_BYTES = 10 * 1024 * 1024;

const DOCUMENT_EXTENSIONS = [".pdf", ".docx", ".txt"];
const IMAGE_EXTENSIONS = [".png", ".jpg", ".jpeg", ".webp"];

/** For the file input's `accept`: extensions and their media types. */
export const REQUIREMENT_FILE_ACCEPT = [
  ...DOCUMENT_EXTENSIONS,
  ...IMAGE_EXTENSIONS,
  "application/pdf",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  "text/plain",
  "image/png",
  "image/jpeg",
  "image/webp",
].join(",");

/** Server error codes the page has a translated message for. */
export const REQUIREMENT_FILE_ERROR_CODES = [
  "empty",
  "too_large",
  "legacy_doc",
  "unsupported",
  "mismatch",
  "image_too_large",
  "no_text",
  "unreadable",
  "encrypted",
  "timeout",
  "busy",
  "ocr_unavailable",
] as const;

export type RequirementFileProblem = (typeof REQUIREMENT_FILE_ERROR_CODES)[number];

function extension(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot >= 0 ? name.slice(dot).toLowerCase() : "";
}

export function isImageFile(file: File): boolean {
  return IMAGE_EXTENSIONS.includes(extension(file.name)) || file.type.startsWith("image/");
}

/** A problem visible before uploading, or `null` when the server should decide. */
export function requirementFileProblem(file: File): RequirementFileProblem | null {
  const ext = extension(file.name);
  if (ext === ".doc") return "legacy_doc";
  if (file.size === 0) return "empty";
  if (file.size > REQUIREMENT_FILE_MAX_BYTES) return "too_large";
  if ([...DOCUMENT_EXTENSIONS, ...IMAGE_EXTENSIONS].includes(ext)) return null;
  // No known extension: a recognised media type (e.g. a pasted screenshot) is fine.
  return ext === "" && file.type && REQUIREMENT_FILE_ACCEPT.split(",").includes(file.type) ? null : "unsupported";
}

export function isRequirementFileErrorCode(code: string | undefined): code is RequirementFileProblem {
  return (REQUIREMENT_FILE_ERROR_CODES as readonly string[]).includes(code ?? "");
}
