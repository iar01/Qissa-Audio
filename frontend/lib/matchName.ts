interface Matched {
  chapter_number: number | null;
  chapter_title: string | null;
  filename: string;
}

/** How an earlier chapter is named when something matches it: chapter 3, "The Ford". The file
 * name is used only when the chapter has neither a number nor a title. */
export function matchName({ chapter_number, chapter_title, filename }: Matched): string {
  const parts: string[] = [];
  if (chapter_number != null) parts.push(`chapter ${chapter_number}`);
  if (chapter_title) parts.push(`"${chapter_title}"`);
  return parts.length === 0 ? filename : parts.join(", ");
}

/** The same, for the original an upload result points at. */
export function originalName(duplicate: {
  original_chapter_number?: number | null;
  original_chapter_title?: string | null;
  original_filename: string | null;
}): string {
  if (!duplicate.original_filename) return "an earlier upload";
  return matchName({
    chapter_number: duplicate.original_chapter_number ?? null,
    chapter_title: duplicate.original_chapter_title ?? null,
    filename: duplicate.original_filename,
  });
}
