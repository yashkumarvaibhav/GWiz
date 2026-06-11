import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeSanitize, { defaultSchema } from "rehype-sanitize";
import rehypeHighlight from "rehype-highlight";
import { Check, Copy } from "lucide-react";
import { isValidElement, useEffect, useRef, useState } from "react";
import type { HTMLAttributes, ReactNode } from "react";

const SANITIZE_SCHEMA = {
  ...defaultSchema,
  attributes: {
    ...defaultSchema.attributes,
    a: [
      ...(defaultSchema.attributes?.a ?? []),
      ["target"],
      ["rel"],
    ],
  },
};

type AnchorProps = {
  href?: string;
  children?: ReactNode;
};

function ExternalLink({ href, children }: AnchorProps) {
  if (!href) return <span>{children}</span>;
  return (
    <a href={href} rel="noreferrer noopener" target="_blank">
      {children}
    </a>
  );
}

function extractLanguage(children: ReactNode): string {
  const nodes = Array.isArray(children) ? children : [children];
  for (const node of nodes) {
    if (!isValidElement(node)) continue;
    const className = (node.props as { className?: string }).className ?? "";
    const match = /language-([\w-]+)/.exec(className);
    if (match) return match[1];
  }
  return "";
}

function CodeBlock({
  children,
  node: _node,
  ...props
}: HTMLAttributes<HTMLPreElement> & { node?: unknown }) {
  const preRef = useRef<HTMLPreElement>(null);
  const copyResetTimerRef = useRef<number>();
  const [copied, setCopied] = useState(false);
  const language = extractLanguage(children);

  useEffect(() => () => window.clearTimeout(copyResetTimerRef.current), []);

  const handleCopy = async () => {
    const text = preRef.current?.textContent ?? "";
    if (!text || !navigator.clipboard?.writeText) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.clearTimeout(copyResetTimerRef.current);
      copyResetTimerRef.current = window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // Ignore clipboard failures (permissions / insecure context).
    }
  };

  return (
    <div className="code-block">
      <div className="code-block-header">
        <span className="code-block-lang">{language || "code"}</span>
        <button
          aria-label="Copy code"
          className="code-block-copy"
          onClick={handleCopy}
          title="Copy code"
          type="button"
        >
          {copied ? <Check aria-hidden="true" size={13} /> : <Copy aria-hidden="true" size={13} />}
          <span>{copied ? "Copied" : "Copy"}</span>
        </button>
      </div>
      <pre ref={preRef} {...props}>
        {children}
      </pre>
    </div>
  );
}

export function MarkdownMessage({ content }: { content: string }) {
  return (
    <div className="markdown-message">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[
          [rehypeSanitize, SANITIZE_SCHEMA],
          [rehypeHighlight, { detect: false, ignoreMissing: true }],
        ]}
        components={{
          a: ExternalLink,
          pre: CodeBlock,
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
