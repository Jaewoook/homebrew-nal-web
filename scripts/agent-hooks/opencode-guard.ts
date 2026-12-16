#!/usr/bin/env node
// OpenCode (V2) guard plugin: mirrors scripts/agent-guard's policy at the
// OpenCode permission boundary so secret-file reads/writes are denied and
// live-infrastructure commands prompt, regardless of the session's
// permission config.
//
// Install (global, applies to every project):
//   mkdir -p ~/.config/opencode/plugins
//   cp scripts/agent-hooks/opencode-guard.ts ~/.config/opencode/plugins/
// Override the guard path with HOMEBREW_NAL_WEB_AGENT_GUARD if needed.
import { Plugin } from "@opencode/plugin"

import { execFileSync } from "node:child_process"

const GUARD =
  process.env.HOMEBREW_NAL_WEB_AGENT_GUARD ??
  process.env.NAL_AGENT_GUARD ??
  "/Users/jaewookahn/repos/homebrew-nal-web/scripts/agent-guard"

function guard(tool, text) {
  if (!text) return { decision: "allow", reason: "" }
  try {
    const out = execFileSync(GUARD, {
      input: JSON.stringify({ tool, text }),
      encoding: "utf8",
      timeout: 10_000,
    })
    return JSON.parse(out)
  } catch {
    // Fail open on guard errors; OpenCode's own permission rules still apply.
    return { decision: "allow", reason: "" }
  }
}

function classify(tool, input) {
  const command = input?.command ?? input?.cmd
  if (typeof command === "string") return { tool: "command", text: command }
  const filePath = input?.filePath ?? input?.path ?? input?.file
  if (typeof filePath === "string") {
    const kind = tool === "read" ? "read" : "write"
    return { tool: kind, text: filePath }
  }
  return { tool: "other", text: JSON.stringify(input ?? {}) }
}

export default Plugin.define({
  id: "homebrew-nal-web-guard",
  async setup(ctx) {
    // Review every permission decision; escalate to deny/ask per policy.
    await ctx.permission.hook("evaluate", (event) => {
      const source = event.source
      if (!source || source.type !== "tool") return
      // The evaluate hook sees action/resources, not full tool args; the
      // resources carry the paths/commands OpenCode matched rules against.
      const text = event.resources.join(" ")
      const kind =
        event.action === "read"
          ? "read"
          : event.action === "edit" || event.action === "write"
            ? "write"
            : "command"
      const verdict = guard(kind, text)
      if (verdict.decision === "deny") {
        event.effect = "deny"
        event.message = verdict.reason
      } else if (verdict.decision === "ask" && event.effect === "allow") {
        event.effect = "ask"
        event.message = verdict.reason
      }
    })

    // Hard backstop for tools that never raise a permission request
    // (auto-allowed rules): deny directly before execution.
    await ctx.tool.hook("execute.before", (event) => {
      const classified = classify(event.tool, event.input)
      const verdict = guard(classified.tool, classified.text)
      if (verdict.decision === "deny") {
        throw new Error(`homebrew-nal-web agent boundary: ${verdict.reason}`)
      }
    })
  },
})
