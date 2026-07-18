"use client";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
// remarkBreaks removed - it converts every \n to <br>, causing excessive spacing in traditional UI
import rehypeHighlight from "rehype-highlight";
import rehypeRaw from "rehype-raw";
import rehypeKatex from "rehype-katex";
// rehypeMathJax removed - conflicts with rehypeKatex when both loaded simultaneously

import "katex/dist/katex.min.css";

import { sanitizeForReact } from '@/utils/content-cleaner';

interface MarkdownProps {
  children: string | null | undefined;
  className?: string;
}

const Markdown = ({ children, className = "" }: MarkdownProps) => {
  const safeContent = sanitizeForReact(children || "");
  
  // Pre-process content to remove problematic patterns
  const processedContent = safeContent
    // Remove horizontal rules completely
    .replace(/^---+$/gm, '')
    // Remove whitespace-only lines
    .replace(/^[ \t]+$/gm, '')
    // Clean up excessive newlines (3+ → 2)
    .replace(/\n{3,}/g, '\n\n')
    // Convert loose lists to tight: collapse \n\n between list items
    .replace(/^([ \t]*[-*+]\s+.+)\n\n(?=[ \t]*[-*+]\s)/gm, '$1\n')
    .replace(/^([ \t]*\d+[.)]\s+.+)\n\n(?=[ \t]*\d+[.)]\s)/gm, '$1\n')
    // Remove stray <br> tags that add extra spacing
    .replace(/<br\s*\/?>\s*<br\s*\/?>/gi, '')
    // Remove standalone <br> tags entirely (remark handles line breaks)
    .replace(/<br\s*\/?>/gi, '')
    .trim();

  return (
    <div className={`markdown-body ${className}`} style={{ whiteSpace: 'normal' }}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[rehypeRaw, rehypeHighlight, rehypeKatex]}
        components={{
          // Links — workspace PDF links open in side panel; all others in new tab
          a: ({ href, ...props }) => {
            if (href?.startsWith("/workspace/") && href.endsWith(".pdf")) {
              // Route through same-origin proxy to avoid CORS issues with the
              // cross-origin FastAPI backend. /api/workspace/* proxies to backend.
              const proxyUrl = href.replace("/workspace/", "/api/workspace/");
              return (
                <a
                  href={proxyUrl}
                  className="text-primary hover:underline cursor-pointer"
                  onClick={(e) => {
                    e.preventDefault();
                    window.dispatchEvent(
                      new CustomEvent("open-pdf", { detail: { url: proxyUrl } })
                    );
                  }}
                  {...props}
                />
              );
            }
            return (
              <a
                target="_blank"
                rel="noopener noreferrer"
                className="text-primary hover:underline"
                href={href}
                {...props}
              />
            );
          },
          
          // Headers - Chat-scaled sizes (inline styles override github-markdown.css)
          h1: ({ ...props }) => <h1 style={{ marginTop: '0.5rem', marginBottom: '0.25rem' }} className="text-base font-bold" {...props} />,
          h2: ({ ...props }) => <h2 style={{ marginTop: '0.4rem', marginBottom: '0.2rem', borderBottom: 'none', paddingBottom: 0 }} className="text-sm font-bold" {...props} />,
          h3: ({ ...props }) => <h3 style={{ marginTop: '0.3rem', marginBottom: '0.15rem' }} className="text-sm font-semibold" {...props} />,

          // Paragraphs - minimal margin (inline styles beat CSS specificity)
          p: ({ ...props }) => <p style={{ marginTop: 0, marginBottom: '0.15rem' }} className="leading-relaxed" {...props} />,
          
          // Strong/Bold
          strong: ({ ...props }) => <strong className="font-semibold" {...props} />,
          
          // Lists - compact spacing (inline styles for specificity)
          ul: ({ ...props }) => <ul style={{ marginTop: 0, marginBottom: '0.15rem', paddingLeft: '1.25em' }} {...props} />,
          ol: ({ ...props }) => <ol style={{ marginTop: 0, marginBottom: '0.15rem', paddingLeft: '1.25em' }} className="list-decimal list-inside" {...props} />,
          li: ({ children, ...props }) => (
              <li
                style={{ marginTop: 0, marginBottom: 0 }}
                {...props}
              >
                {children}
              </li>
          ),
          
          // CRITICAL: Remove horizontal rules completely
          hr: () => null,
          
          // Pre blocks - compact
          pre: ({ children, ...props }) => (
            <pre
              style={{ marginTop: '0.15rem', marginBottom: '0.15rem' }}
              className="bg-muted dark:bg-secondary/50 rounded-lg p-3 overflow-x-auto border border-border text-sm"
              {...props}
            >
              {children}
            </pre>
          ),
          
          // Code blocks
          code: ({ className, children, ...props }) => {
            const match = /language-(\w+)/.exec(className || '');
            const isInline = !match && typeof children === 'string' && !children.includes('\n');

            if (isInline) {
              return (
                <code 
                  className="bg-muted px-1 py-0.5 rounded text-xs font-mono"
                  {...props}
                >
                  {children}
                </code>
              );
            }
            
            // For code blocks, check if it's JSON and format it
            let content = children;
            if (className === 'language-json' && typeof children === 'string') {
              try {
                const parsed = JSON.parse(children);
                content = JSON.stringify(parsed, null, 2);
              } catch (e) {
                content = children;
              }
            }
            
            return (
              <code className={`${className || ''} font-mono`} {...props}>
                {content}
              </code>
            );
          },
          
          // Line breaks - suppress to prevent excessive spacing
          br: () => null,

          // Blockquotes - compact (inline styles for specificity)
          blockquote: ({ ...props }) => (
            <blockquote
              style={{ marginTop: '0.15rem', marginBottom: '0.15rem' }}
              className="border-l-4 border-border pl-3 italic text-sm"
              {...props}
            />
          ),
          
          // Tables - compact
          table: ({ ...props }) => (

              <table className="min-w-full divide-y divide-border text-sm my-0.5 block overflow-x-auto" {...props} />

          ),
          thead: ({ ...props }) => (
            <thead className="bg-muted dark:bg-secondary" {...props} />
          ),
          tbody: ({ ...props }) => (
            <tbody className="bg-background divide-y divide-border" {...props} />
          ),
          th: ({ ...props }) => (
            <th className="px-3 py-1 text-left text-xs font-medium text-muted-foreground uppercase tracking-wider" {...props} />
          ),
          td: ({ ...props }) => (
            <td className="px-3 py-1 whitespace-nowrap text-sm" {...props} />
          ),
        }}
      >
        {processedContent}
      </ReactMarkdown>
    </div>
  );
};

export default Markdown;