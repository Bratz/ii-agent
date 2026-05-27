"use client";

import { useState, useEffect } from "react";
import { ExternalLink, FileText, Loader2 } from "lucide-react";

interface PdfViewerProps {
  url: string;
}

export default function PdfViewer({ url }: PdfViewerProps) {
  const [loading, setLoading] = useState(true);

  // Reset loading when URL changes
  useEffect(() => {
    if (url) setLoading(true);
  }, [url]);

  if (!url) {
    return (
      <div className="h-[calc(100vh-178px)] glass-subtle border border-white/[0.06] rounded-lg overflow-hidden shadow-sm flex items-center justify-center text-muted-foreground">
        <div className="text-center space-y-2">
          <FileText className="size-12 mx-auto opacity-30" />
          <p className="text-sm">No PDF open</p>
        </div>
      </div>
    );
  }

  return (
    <div className="h-[calc(100vh-178px)] glass-subtle border border-white/[0.06] rounded-lg overflow-hidden shadow-sm flex flex-col">
      {/* Toolbar â€” glass-medium for interactive header */}
      <div className="flex items-center gap-2 px-3 py-2.5 glass-medium border-b border-white/[0.06] shrink-0">
        <div className="flex gap-1.5">
          <div className="w-3 h-3 rounded-full bg-[#ff5f57]" />
          <div className="w-3 h-3 rounded-full bg-[#febc2e]" />
          <div className="w-3 h-3 rounded-full bg-[#28c840]" />
        </div>
        <div className="flex-1 flex items-center overflow-hidden">
          <div className="bg-secondary px-3 py-1.5 rounded-lg w-full flex items-center gap-2 transition-colors">
            <FileText className="h-3.5 w-3.5 text-foreground flex-shrink-0" />
            <span className="text-sm text-foreground truncate flex-1 font-medium">
              {decodeURIComponent(url.split("/").pop() || "")}
            </span>
          </div>
        </div>
        <div className="flex items-center gap-1">
          <a
            href={url}
            target="_blank"
            rel="noopener noreferrer"
            title="Open in new tab"
            className="p-1.5 rounded hover:bg-white/[0.08] transition-colors"
          >
            <ExternalLink className="h-4 w-4 text-foreground" />
          </a>
        </div>
      </div>

      {/* Loading indicator */}
      {loading && (
        <div className="flex items-center justify-center py-8">
          <Loader2 className="size-6 animate-spin text-primary" />
          <span className="ml-2 text-sm text-muted-foreground">Loading PDF...</span>
        </div>
      )}

      {/* PDF viewer â€” relative/absolute for guaranteed sizing */}
      <div className="flex-1 relative bg-black/80">
        <embed
          src={url}
          type="application/pdf"
          style={{
            position: "absolute",
            top: 0,
            left: 0,
            width: "100%",
            height: "100%",
            border: "none",
          }}
          onLoad={() => setLoading(false)}
        />
      </div>
    </div>
  );
}
