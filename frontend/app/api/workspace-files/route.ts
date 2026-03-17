/**
 * Read bootstrap .md files from the workspace directory on disk.
 *
 * Accepts POST { workspacePath: string, filename: string }
 * Only allows a fixed set of filenames (HEARTBEAT.md, AGENTS.md, TOOLS.md,
 * BOOTSTRAP.md, USER.md) to prevent arbitrary file reads.
 *
 * Returns { content: string, exists: boolean, charCount: number }
 */
import { NextResponse } from "next/server";
import fs from "fs/promises";
import path from "path";

// Allowlisted filenames — matches workspace_manager._BOOTSTRAP_FILE_MAP
const ALLOWED_FILES = new Set([
  "BOOTSTRAP.md",
  "USER.md",
  "HEARTBEAT.md",
  "AGENTS.md",
  "TOOLS.md",
  "MEMORY.md",
]);

const MAX_FILE_CHARS = 20_000; // matches _MAX_BOOTSTRAP_FILE_CHARS in workspace_manager.py

export async function POST(request: Request) {
  try {
    const { workspacePath, filename } = await request.json();

    if (!workspacePath || !filename) {
      return NextResponse.json(
        { error: "workspacePath and filename are required" },
        { status: 400 }
      );
    }

    // Security: only allow known filenames
    if (!ALLOWED_FILES.has(filename)) {
      return NextResponse.json(
        { error: `File "${filename}" is not in the allowlist` },
        { status: 403 }
      );
    }

    const filePath = path.join(workspacePath, filename);

    try {
      const raw = await fs.readFile(filePath, "utf-8");
      const content = raw.slice(0, MAX_FILE_CHARS);
      return NextResponse.json({
        content,
        exists: true,
        charCount: raw.length,
        truncated: raw.length > MAX_FILE_CHARS,
      });
    } catch {
      // File does not exist — not an error, just empty
      return NextResponse.json({
        content: "",
        exists: false,
        charCount: 0,
        truncated: false,
      });
    }
  } catch {
    return NextResponse.json(
      { error: "Failed to process request" },
      { status: 500 }
    );
  }
}
