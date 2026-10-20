"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { ERROR_TYPE_LABELS, type ErrorType } from "@/lib/types";

interface Props {
  messageId: string;
  sessionId: string;
  question: string;
  answer: string;
  paperIds: string[];
}

const ERROR_TYPE_ORDER: ErrorType[] = [
  "hallucination",
  "citation",
  "figure",
  "metric",
  "other",
];

/**
 * 用户反馈闭环：👍 / 👎 + 错误类型归类 + 备注。
 *
 * 点踩必须选错误类型（幻觉 / 引用 / 图表 / 数值 / 其他），
 * 这样 bad case 才能按类聚合、定向驱动 Prompt 迭代——
 * 系统因此具备在线反馈迭代能力，不是一次性静态 RAG。
 */
export default function FeedbackBar({ messageId, sessionId, question, answer, paperIds }: Props) {
  const [rating, setRating] = useState<"up" | "down" | "">("");
  const [errorType, setErrorType] = useState<ErrorType | "">("");
  const [comment, setComment] = useState("");
  const [state, setState] = useState<"idle" | "open" | "sending" | "done" | "error">("idle");
  const [error, setError] = useState("");
  const sending = state === "sending";

  const rate = (r: "up" | "down") => {
    setRating(r);
    setState("open");
  };

  const submit = async (withComment: boolean) => {
    setState("sending");
    try {
      await api.submitFeedback({
        session_id: sessionId,
        message_id: messageId,
        question,
        answer,
        rating: rating as "up" | "down",
        comment: withComment ? comment : "",
        // 仅点踩时携带错误类型，用于 bad case 归类复盘
        error_type: rating === "down" ? errorType : "",
        paper_ids: paperIds,
      });
      setState("done");
    } catch (e) {
      setError((e as Error).message);
      setState("error");
    }
  };

  if (state === "done") {
    return (
      <div className="mt-2 flex items-center gap-1.5 border-t border-ink-100 pt-2 text-[11px] text-emerald-600">
        <span aria-hidden>✓</span>
        <span>已记录反馈，感谢！差评样本会进入 bad case 清单用于迭代</span>
      </div>
    );
  }

  return (
    <div className="mt-2 border-t border-ink-100 pt-2 print:hidden">
      <div className="flex items-center gap-2">
        <span className="text-[11px] text-ink-500">这个回答有帮助吗？</span>
        <button
          onClick={() => rate("up")}
          disabled={sending}
          className="rounded-md border border-ink-200 px-2 py-0.5 text-[11px] text-ink-600 transition-colors hover:border-emerald-300 hover:bg-emerald-50 hover:text-emerald-700 disabled:opacity-50"
        >
          👍 有用
        </button>
        <button
          onClick={() => rate("down")}
          disabled={sending}
          className="rounded-md border border-ink-200 px-2 py-0.5 text-[11px] text-ink-600 transition-colors hover:border-rose-300 hover:bg-rose-50 hover:text-rose-700 disabled:opacity-50"
        >
          👎 有问题
        </button>
      </div>

      {state === "open" && (
        <div className="mt-2 space-y-2">
          {rating === "down" && (
            <div>
              <p className="mb-1 text-[11px] font-medium text-ink-600">
                问题类型 <span className="text-rose-500">*</span>
                <span className="ml-1 font-normal text-ink-400">（用于 bad case 归类与 Prompt 迭代）</span>
              </p>
              <div className="flex flex-wrap gap-1.5">
                {ERROR_TYPE_ORDER.map((t) => (
                  <button
                    key={t}
                    onClick={() => setErrorType(t)}
                    className={`rounded-md border px-2 py-0.5 text-[11px] transition-colors ${
                      errorType === t
                        ? "border-rose-300 bg-rose-50 font-medium text-rose-700"
                        : "border-ink-200 text-ink-600 hover:border-rose-200 hover:bg-rose-50/50"
                    }`}
                  >
                    {ERROR_TYPE_LABELS[t]}
                  </button>
                ))}
              </div>
            </div>
          )}
          <textarea
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            rows={2}
            autoFocus
            placeholder="补充说明（可选）：错在哪、引用是否准确、缺什么证据…"
            className="input resize-none py-1.5 text-[11px]"
          />
          <div className="flex items-center gap-2">
            <button
              onClick={() => submit(true)}
              disabled={sending || (rating === "down" && !errorType)}
              className="btn-primary px-2.5 py-1 text-[11px] disabled:opacity-50"
            >
              {sending ? "提交中…" : "提交反馈"}
            </button>
            <button
              onClick={() => submit(false)}
              disabled={sending || (rating === "down" && !errorType)}
              className="text-[11px] text-ink-500 underline hover:text-ink-700 disabled:opacity-50"
            >
              仅打分不备注
            </button>
            {rating === "down" && !errorType && (
              <span className="text-[11px] text-ink-400">请先选择问题类型</span>
            )}
          </div>
        </div>
      )}

      {state === "error" && <p className="mt-1 text-[11px] text-rose-600">{error}</p>}
    </div>
  );
}
