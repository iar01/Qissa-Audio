"use client";

import Link from "next/link";
import type { ComponentProps } from "react";
import { requestUploadReset } from "@/lib/uploadReset";

/** A link to the upload page that also clears it for a fresh batch. */
export function HomeLink(props: Omit<ComponentProps<typeof Link>, "href">) {
  return (
    <Link
      {...props}
      href="/"
      onClick={(event) => {
        props.onClick?.(event);
        requestUploadReset();
      }}
    />
  );
}
