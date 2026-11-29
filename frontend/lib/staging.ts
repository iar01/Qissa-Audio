/**
 * Files the person has added but not uploaded yet. They can be reordered and
 * given chapter titles before anything is sent.
 */
import { naturalCompare } from "./format";

export interface StagedFile {
  id: string;
  file: File;
  title: string;
}

let sequence = 0;
const nextId = () => `s${Date.now().toString(36)}${(sequence++).toString(36)}`;

/** "chapter_03-the-river.mp3" -> "Chapter 03 the river" */
export function titleFromFilename(filename: string): string {
  const base = filename
    .replace(/\.[^.]+$/, "")
    .replace(/[_-]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  return base.charAt(0).toUpperCase() + base.slice(1);
}

/** Same file picked twice: same name, size and modified time. */
function sameFile(a: File, b: File): boolean {
  return a.name === b.name && a.size === b.size && a.lastModified === b.lastModified;
}

export function stageFiles(existing: StagedFile[], files: File[]): StagedFile[] {
  const fresh = files
    .filter((file) => !existing.some((s) => sameFile(s.file, file)))
    .sort((a, b) => naturalCompare(a.name, b.name))
    .map((file) => ({ id: nextId(), file, title: titleFromFilename(file.name) }));
  return [...existing, ...fresh];
}

export function moveItem<T>(items: T[], from: number, to: number): T[] {
  if (from === to || from < 0 || to < 0 || from >= items.length || to >= items.length) return items;
  const next = [...items];
  const [moved] = next.splice(from, 1);
  next.splice(to, 0, moved);
  return next;
}

export function sortByFilename(items: StagedFile[]): StagedFile[] {
  return [...items].sort((a, b) => naturalCompare(a.file.name, b.file.name));
}
