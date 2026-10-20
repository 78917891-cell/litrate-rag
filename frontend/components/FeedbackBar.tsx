"use client";

import { useState } from "react";
import { api } from "@/lib/api";

interface Props {
  messageId: string;
  sessionId: string;
  question: string;
  answer: string;
  paperIds: string[];
}

/**
 * 用户反馈闭环：👍 / 👎 + 备注。
 *
 * 差评样本会进入后端 bad case 清单，用于反哺 Prompt 调参与评测集扩充——
 * 系统因此具备在线反馈迭代能力，不是一次性静态 RAG。
 */
export default function FeedbackBar({ messageId, sessionId, question, answer, paperIds }: Props) {
  const [rating, setRating] = useState<"up" | "down" | "">("");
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
        <div className="mt-2 space-y-1.5">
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
              disabled={sending}
              className="btn-primary px-2.5 py-1 text-[11px] disabled:opacity-50"
            >
              {sending ? "提交中…" : "提交反馈"}
            </button>
            <button
              onClick={() => submit(false)}
              disabled={sending}
              className="text-[11px] text-ink-500 underline hover:text-ink-700 disabled:opacity-50"
            >
              仅打分不备注
            </button>
          </div>
        </div>
      )}

      {state === "error" && <p className="mt-1 text-[11px] text-rose-600">{error}</p>}
    </div>
  );
}
