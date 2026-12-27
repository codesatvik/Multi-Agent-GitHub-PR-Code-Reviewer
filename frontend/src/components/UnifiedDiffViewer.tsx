import { Fragment, useState } from "react";
import { ChevronDown, ChevronRight, FileCode2 } from "lucide-react";
import type { EvaluatedFinding, ParsedFileDiff, Severity } from "../types/review";
import { InlineCommentThread } from "./InlineCommentThread";

interface UnifiedDiffViewerProps {
  files: ParsedFileDiff[];
  findings: EvaluatedFinding[];
  reviewId: string | null;
}

function normalizePath(path: string): string {
  return path.replace(/^(a\/|b\/|\.\/)/, "").trim();
}

function fileMatchesFinding(filePath: string, findingFile: string): boolean {
  const f = normalizePath(filePath);
  const t = normalizePath(findingFile);
  return f === t || f.endsWith(`/${t}`) || t.endsWith(`/${f}`);
}

const LINE_BORDER_BY_SEVERITY: Record<Severity, string> = {
  CRITICAL: "border-l-2 border-l-[#DA3633]",
  HIGH: "border-l-2 border-l-[#D29922]",
  MEDIUM: "border-l-2 border-l-[#D29922]/70",
  LOW: "border-l-2 border-l-[#8B949E]",
};

function FileDiffCard({
  file,
  fileFindings,
  reviewId,
}: {
  file: ParsedFileDiff;
  fileFindings: EvaluatedFinding[];
  reviewId: string | null;
}) {
  const [collapsed, setCollapsed] = useState<boolean>(false);

  const renderedNewLines: number[] = [];
  for (const hunk of file.hunks) {
    for (const dline of hunk.lines) {
      if (dline.new_line_no !== null) {
        renderedNewLines.push(dline.new_line_no);
      }
    }
  }

  const anchoredByLine = new Map<number, EvaluatedFinding[]>();
  const unanchored: EvaluatedFinding[] = [];

  for (const finding of fileFindings) {
    if (renderedNewLines.length === 0) {
      unanchored.push(finding);
      continue;
    }
    let anchorLine: number | null = null;
    if (renderedNewLines.includes(finding.line_end)) {
      anchorLine = finding.line_end;
    } else if (renderedNewLines.includes(finding.line_start)) {
      anchorLine = finding.line_start;
    } else {
      let bestLine = renderedNewLines[0];
      let bestDist = Math.abs(bestLine - finding.line_end);
      for (const ln of renderedNewLines) {
        const dist = Math.abs(ln - finding.line_end);
        if (dist < bestDist) {
          bestDist = dist;
          bestLine = ln;
        }
      }
      anchorLine = bestLine;
    }

    const bucket = anchoredByLine.get(anchorLine) ?? [];
    bucket.push(finding);
    anchoredByLine.set(anchorLine, bucket);
  }

  const getLineSeverity = (newLineNo: number | null): Severity | null => {
    if (newLineNo === null) return null;
    for (const f of fileFindings) {
      if (newLineNo >= f.line_start && newLineNo <= f.line_end) {
        return f.severity;
      }
    }
    return null;
  };

  return (
    <div className="overflow-hidden rounded-md border border-[#30363D] bg-[#0D1117]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#30363D] bg-[#161B22] px-3.5 py-2">
        <button
          type="button"
          onClick={() => setCollapsed((prev) => !prev)}
          className="flex min-w-0 items-center gap-2 text-left"
        >
          {collapsed ? (
            <ChevronRight className="h-4 w-4 shrink-0 text-[#8B949E]" />
          ) : (
            <ChevronDown className="h-4 w-4 shrink-0 text-[#8B949E]" />
          )}
          <FileCode2 className="h-4 w-4 shrink-0 text-[#8B949E]" />
          <span className="truncate font-mono text-xs font-medium text-[#E6EDF3]">
            {file.path}
          </span>
        </button>

        <div className="flex items-center gap-3 font-mono text-[11px]">
          {fileFindings.length > 0 && (
            <span className="rounded-full border border-[#30363D] bg-[#21262D] px-2 py-0.5 text-[#E6EDF3]">
              {fileFindings.length}{" "}
              {fileFindings.length === 1 ? "thread" : "threads"}
            </span>
          )}
          <span>
            <span className="text-[#3FB950]">+{file.additions}</span>{" "}
            <span className="text-[#F85149]">−{file.deletions}</span>
          </span>
        </div>
      </div>

      {!collapsed && (
        <div className="overflow-x-auto">
          <table className="w-full border-collapse font-mono text-[12.5px] leading-[20px]">
            <tbody>
              {file.hunks.map((hunk, hunkIdx) => (
                <Fragment key={`${file.path}-hunk-${hunkIdx}`}>
                  <tr className="border-y border-[#21262D] bg-[#161B22]/70 text-[#8B949E]">
                    <td className="w-11 select-none border-r border-[#21262D] px-2 py-1 text-right text-[11px]">
                      ···
                    </td>
                    <td className="w-11 select-none border-r border-[#21262D] px-2 py-1 text-right text-[11px]">
                      ···
                    </td>
                    <td colSpan={2} className="px-3 py-1 text-[11.5px]">
                      {hunk.header}
                    </td>
                  </tr>

                  {hunk.lines.map((dline, lineIdx) => {
                    const lineSeverity = getLineSeverity(dline.new_line_no);
                    const anchored =
                      dline.new_line_no !== null
                        ? anchoredByLine.get(dline.new_line_no)
                        : undefined;

                    const rowBg =
                      dline.line_type === "add"
                        ? "bg-[#238636]/14"
                        : dline.line_type === "remove"
                          ? "bg-[#DA3633]/14"
                          : "bg-[#0D1117]";

                    const gutterBg =
                      dline.line_type === "add"
                        ? "bg-[#238636]/24 text-[#3FB950]"
                        : dline.line_type === "remove"
                          ? "bg-[#DA3633]/24 text-[#F85149]"
                          : "bg-[#0D1117] text-[#6E7681]";

                    const sign =
                      dline.line_type === "add"
                        ? "+"
                        : dline.line_type === "remove"
                          ? "−"
                          : " ";

                    const signColor =
                      dline.line_type === "add"
                        ? "text-[#3FB950]"
                        : dline.line_type === "remove"
                          ? "text-[#F85149]"
                          : "text-[#6E7681]";

                    return (
                      <Fragment key={`${hunkIdx}-${lineIdx}`}>
                        <tr
                          className={`${rowBg} ${lineSeverity ? LINE_BORDER_BY_SEVERITY[lineSeverity] : ""}`}
                        >
                          <td
                            className={`w-11 select-none border-r border-[#21262D] px-2 py-0.5 text-right text-[11px] ${gutterBg}`}
                          >
                            {dline.old_line_no ?? ""}
                          </td>
                          <td
                            className={`w-11 select-none border-r border-[#21262D] px-2 py-0.5 text-right text-[11px] ${gutterBg}`}
                          >
                            {dline.new_line_no ?? ""}
                          </td>
                          <td
                            className={`w-5 select-none pl-2 pr-1 py-0.5 text-center ${signColor}`}
                          >
                            {sign}
                          </td>
                          <td className="whitespace-pre pr-4 py-0.5 text-[#E6EDF3]">
                            {dline.content}
                          </td>
                        </tr>

                        {anchored && anchored.length > 0 && (
                          <tr className="bg-[#0D1117]">
                            <td colSpan={4} className="border-y border-[#30363D] px-4 py-1">
                              {anchored.map((finding) => (
                                <InlineCommentThread
                                  key={finding.id}
                                  finding={finding}
                                  reviewId={reviewId}
                                />
                              ))}
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })}
                </Fragment>
              ))}
            </tbody>
          </table>

          {unanchored.length > 0 && (
            <div className="border-t border-[#30363D] px-4 py-2">
              {unanchored.map((finding) => (
                <InlineCommentThread
                  key={finding.id}
                  finding={finding}
                  reviewId={reviewId}
                />
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function UnifiedDiffViewer({
  files,
  findings,
  reviewId,
}: UnifiedDiffViewerProps) {
  if (files.length === 0) {
    return (
      <div className="rounded-md border border-[#30363D] bg-[#161B22] p-6 text-center text-xs text-[#8B949E]">
        No reviewable source hunks were found in this diff.
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {files.map((file) => {
        const matched = findings.filter((f) => fileMatchesFinding(file.path, f.file));
        return (
          <FileDiffCard
            key={file.path}
            file={file}
            fileFindings={matched}
            reviewId={reviewId}
          />
        );
      })}
    </div>
  );
}
