/**
 * Clicking Upload or the Qissa name starts a fresh upload: no book chosen from before, and
 * the finished files of the last batch cleared. The links fire this event; the upload page
 * listens. (Next keeps a visited page's state, so navigating alone would not reset it.)
 */
export const UPLOAD_RESET_EVENT = "qissa:upload-reset";

export function requestUploadReset(): void {
  window.dispatchEvent(new Event(UPLOAD_RESET_EVENT));
}
