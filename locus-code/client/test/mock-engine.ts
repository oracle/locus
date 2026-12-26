// Copyright (c) 2026 Oracle and/or its affiliates.
// Licensed under the Universal Permissive License v1.0 as shown at
// https://oss.oracle.com/licenses/upl/

/**
 * A scripted ACP agent that follows docs/code/protocol.md, for tests and manual
 * runs of the client. Behaviour is chosen by the first word of the prompt:
 *
 *   edit | write   permission with a diff preview, then a `diff` result
 *   bash | run     permission for a command, 60 lines of streamed output
 *   plan | todo    a task list that evolves next to tool calls
 *   task | explore a `task` call with nested child calls
 *   ask            `_locus/ask_user`, the answers are echoed
 *   error          a failed turn (`_meta.locus.error`) and an error notice
 *   crash          the process exits non-zero with text on stderr
 *   slow           runs until cancelled, answers `cancelled`
 *   loop           starts a loop: a round now, then `_locus/wake` for the next
 *   unloop         takes back the wake that is waiting
 *   suggest        an answer, then `_locus/suggestion` with a guess at the next message
 *   anything else  a streamed Markdown answer with thinking first
 *
 * Bundled to `dist-test/mock-engine.js`; run directly it serves stdio.
 */
import { Readable, Writable } from "node:stream";
import { pathToFileURL } from "node:url";
import {
  agent,
  methods,
  ndJsonStream,
  RequestError,
  type AgentApp,
  type AgentContext,
  type Stream,
} from "@agentclientprotocol/sdk";

export interface MockOptions {
  /** Milliseconds between streamed chunks. */
  delay?: number | undefined;
  /** Called for the `crash` prompt; the default exits the process. */
  onCrash?: () => void;
}

type Json = Record<string, unknown>;

/** A parameter as text: what `String` gives for the values a request carries. */
function asText(value: unknown): string {
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) return value.map(asText).join(",");
  return value === null || value === undefined ? "" : JSON.stringify(value);
}

interface Session {
  id: string;
  cwd: string;
  mode: string;
  model: string;
  cancelled: boolean;
  wake: (() => void) | null;
  allowed: Set<string>;
  /** Wakes sent to the client and not started yet: id to the prompt of the round. */
  rounds: Map<string, string>;
  used: number;
  cost: number;
  tokens: { input: number; output: number; cached: number; total: number };
  turns: number;
  /** How hard the model thinks: a level, or `default`. */
  effort: string;
  /** The model that guesses the next message, or `off`. */
  suggestions: string;
}

export const MOCK_MODELS = [
  { value: "oci:openai.gpt-4.1", name: "GPT-4.1", description: "Balanced default" },
  { value: "oci:xai.grok-code-fast-1", name: "Grok Code Fast", description: "Fast edits" },
  { value: "oci:meta.llama-3.3-70b-instruct", name: "Llama 3.3 70B", description: "Open weights" },
];

export const MOCK_EFFORTS = [
  { value: "low", name: "low", description: "quick answers, least thought" },
  { value: "medium", name: "medium", description: "balanced" },
  { value: "high", name: "high", description: "more thought on each step" },
  { value: "default", name: "default", description: "what the model runs at when nobody chose" },
];

export const MOCK_MODES = [
  { id: "default", name: "Ask before changes", description: "reads run; edits and commands ask" },
  {
    id: "accept-edits",
    name: "Accept edits",
    description: "reads and file edits run; commands ask",
  },
  { id: "plan", name: "Plan", description: "reads only; nothing is changed or run" },
  { id: "auto", name: "Auto", description: "everything runs except what a deny rule refuses" },
];

export const MOCK_FILES = [
  "README.md",
  "pyproject.toml",
  "package.json",
  "docs/protocol.md",
  "docs/architecture.md",
  "docs/release notes.md",
  'docs/the "big" plan.md',
  "src/app.py",
  "src/auth/login.py",
  "src/auth/session.py",
  "src/auth/tokens.py",
  "src/server/routes.py",
  "tests/test_login.py",
  "tests/test_session.py",
];

export const MOCK_SESSIONS = [
  { sessionId: "mock-session-a", title: "Fix the flaky login test", minutesAgo: 12, turns: 4 },
  {
    sessionId: "mock-session-b",
    title: "Add retry to the upload client",
    minutesAgo: 60 * 26,
    turns: 9,
  },
];

const COMMANDS = [
  {
    name: "compact",
    description: "Summarise the conversation to free context",
    input: { hint: "[instructions]" },
  },
  { name: "init", description: "Write an AGENTS.md for this project" },
  {
    name: "effort",
    description: "Show or change how hard the model thinks",
    input: { hint: "[level]" },
  },
  {
    name: "suggest",
    description: "Choose the model that suggests your next message",
    input: { hint: "[provider:model | off]" },
  },
  {
    name: "review",
    description: "Review the changes in the working tree",
    input: { hint: "[focus]" },
  },
];

const ANSWER = `# Session handling

The login flow keeps its state in **two places**: the signed cookie and the
*server-side* session row. The \`refresh()\` call is where they drift apart.

## What I found

- The cookie is renewed on every request
- The session row is renewed only on login
  - so a long-lived tab outlives its row
- See the [session docs](https://example.com/docs/session) for the intended contract

| File | Role | Lines |
|---|---|---:|
| src/auth/login.py | issues the cookie | 120 |
| src/auth/session.py | owns the session row | 86 |

\`\`\`python
def refresh(session):
    # renew the row together with the cookie
    session.expires_at = now() + TTL
    return session
\`\`\`

> Renewing both in one place removes the drift.

That is the whole fix: one call site, covered by \`tests/test_session.py\`.
`;

const OLD_FILE = `import time

TTL = 3600


def refresh(session):
    session.cookie = sign(session.id)
    return session


def expired(session):
    return session.expires_at < time.time()
`;

const NEW_FILE = `import time

TTL = 3600


def refresh(session):
    session.cookie = sign(session.id)
    session.expires_at = time.time() + TTL
    return session


def expired(session):
    return session.expires_at <= time.time()
`;

function chunks(text: string, size: number): string[] {
  const out: string[] = [];
  for (let index = 0; index < text.length; index += size) out.push(text.slice(index, index + size));
  return out;
}

export function createMockAgent(options: MockOptions = {}): AgentApp {
  const delay = options.delay ?? 12;
  const sessions = new Map<string, Session>();
  let counter = 0;
  let askUser = false;

  const status = (session: Session): Json => ({
    model: session.model,
    mode: session.mode,
    cwd: session.cwd,
    branch: "main",
    workspace: "host shell",
    contextUsed: session.used,
    contextSize: 128000,
    costUsd: session.cost,
    tokens: session.tokens,
    tools: ["read", "edit", "write", "bash", "grep", "glob", "task", "todo_write"],
    instructions: ["AGENTS.md"],
    title: "",
    sessionId: session.id,
    engine: "mock",
    // Scripted: the open-weights model stands for one that cannot see pictures.
    vision: !session.model.includes("llama"),
    effort: session.effort,
    autoCheck: "on, no call looked at yet",
    answerCheck: "on, no answer checked yet · says so under the answer",
    // As the engine reads them from git: what the empty prompt offers first.
    examples: ["review my changes to src/auth/login.py", "summarize what this branch changes"],
    problems: [],
  });

  const modes = (session: Session): Json => ({
    currentModeId: session.mode,
    availableModes: MOCK_MODES,
  });
  const configOptions = (session: Session): Json[] => [
    {
      id: "model",
      name: "Model",
      category: "model",
      type: "select",
      currentValue: session.model,
      options: MOCK_MODELS,
    },
    {
      id: "effort",
      name: "Effort",
      category: "thought_level",
      type: "select",
      currentValue: session.effort,
      options: MOCK_EFFORTS,
    },
    {
      id: "suggestions",
      name: "Suggestions",
      description:
        "Suggestions send a short request to the model you choose after each of your turns, " +
        "and it is billed like any other request: to your provider account, at that model's price.",
      category: "_suggestions",
      type: "select",
      currentValue: session.suggestions,
      options: [
        {
          value: "off",
          name: "off",
          description: "No suggestions: the empty prompt shows examples",
        },
        ...MOCK_MODELS.map((model) => ({ ...model, name: model.value })),
      ],
    },
  ];

  const openSession = (id: string, cwd: string, meta: unknown): Session => {
    const overrides = ((meta as Json | undefined)?.["locus"] ?? {}) as Json;
    const session: Session = {
      id,
      cwd,
      mode: typeof overrides["mode"] === "string" ? overrides["mode"] : "default",
      model: typeof overrides["model"] === "string" ? overrides["model"] : MOCK_MODELS[0]!.value,
      cancelled: false,
      wake: null,
      allowed: new Set(),
      rounds: new Map(),
      used: 1200,
      cost: 0,
      tokens: { input: 0, output: 0, cached: 0, total: 0 },
      turns: 0,
      effort: "default",
      suggestions: "off",
    };
    sessions.set(id, session);
    return session;
  };

  const requireSession = (id: string): Session => {
    const session = sessions.get(id);
    if (!session) throw RequestError.sessionNotFound(id);
    return session;
  };

  const update = (client: AgentContext, session: Session, payload: Json): Promise<void> =>
    client.notify(methods.client.session.update, {
      sessionId: session.id,
      update: payload,
    } as never);

  /** Waits `ms`; resolves early, with true, when the turn is cancelled. */
  const pause = (session: Session, ms: number): Promise<boolean> =>
    new Promise((resolve) => {
      if (session.cancelled) {
        resolve(true);
        return;
      }
      const timer = setTimeout(() => {
        session.wake = null;
        resolve(session.cancelled);
      }, ms);
      session.wake = () => {
        clearTimeout(timer);
        session.wake = null;
        resolve(true);
      };
    });

  const usage = async (client: AgentContext, session: Session, output: number): Promise<void> => {
    session.used += output + 40;
    session.tokens.output += output;
    session.tokens.input += 40;
    session.tokens.total = session.tokens.input + session.tokens.output;
    session.cost += output * 0.00002;
    await update(client, session, {
      sessionUpdate: "usage_update",
      used: session.used,
      size: 128000,
      cost: { amount: Number(session.cost.toFixed(6)), currency: "USD" },
      _meta: { locus: { tokens: { ...session.tokens } } },
    });
  };

  const stream = async (
    client: AgentContext,
    session: Session,
    kind: "agent_message_chunk" | "agent_thought_chunk",
    text: string,
    messageId: string,
  ): Promise<boolean> => {
    for (const piece of chunks(text, 14)) {
      if (await pause(session, delay)) return true;
      await update(client, session, {
        sessionUpdate: kind,
        content: { type: "text", text: piece },
        messageId,
      });
    }
    return false;
  };

  const think = (client: AgentContext, session: Session, text: string): Promise<boolean> =>
    stream(client, session, "agent_thought_chunk", text, `thought-${(counter += 1)}`);

  const say = (client: AgentContext, session: Session, text: string): Promise<boolean> =>
    stream(client, session, "agent_message_chunk", text, `message-${(counter += 1)}`);

  interface CallSpec {
    title: string;
    kind: string;
    tool: string;
    rawInput: Json;
    content?: Json[];
    parent?: string;
    agentName?: string;
  }

  const startCall = async (
    client: AgentContext,
    session: Session,
    spec: CallSpec,
  ): Promise<string> => {
    const toolCallId = `call-${(counter += 1)}`;
    const locus: Json = { tool: spec.tool };
    if (spec.parent) {
      locus["parentToolCallId"] = spec.parent;
      locus["agent"] = spec.agentName ?? "explorer";
    }
    await update(client, session, {
      sessionUpdate: "tool_call",
      toolCallId,
      title: spec.title,
      kind: spec.kind,
      status: "pending",
      rawInput: spec.rawInput,
      locations: [],
      content: spec.content ?? [],
      _meta: { locus },
    });
    await update(client, session, {
      sessionUpdate: "tool_call_update",
      toolCallId,
      status: "in_progress",
      _meta: { locus },
    });
    return toolCallId;
  };

  const endCall = (
    client: AgentContext,
    session: Session,
    toolCallId: string,
    fields: {
      status: "completed" | "failed";
      summary: string;
      content?: Json[];
      isError?: boolean;
      durationMs?: number;
    },
  ): Promise<void> =>
    update(client, session, {
      sessionUpdate: "tool_call_update",
      toolCallId,
      status: fields.status,
      ...(fields.content ? { content: fields.content } : {}),
      _meta: {
        locus: {
          summary: fields.summary,
          durationMs: fields.durationMs ?? 42,
          isError: fields.isError ?? fields.status === "failed",
        },
      },
    });

  const textContent = (text: string): Json => ({
    type: "content",
    content: { type: "text", text },
  });

  type Decision =
    { allowed: true } | { allowed: false; feedback: string | null; cancelled: boolean };

  /** Asks the client unless the mode or an earlier "always" answer decides. */
  const permit = async (
    client: AgentContext,
    session: Session,
    toolCallId: string,
    spec: CallSpec,
    rule: string,
    reason: string,
  ): Promise<Decision> => {
    if (session.mode === "plan") return { allowed: false, feedback: "plan mode", cancelled: false };
    if (session.mode === "auto" || session.allowed.has(rule)) return { allowed: true };
    if (session.mode === "accept-edits" && spec.kind === "edit") return { allowed: true };
    const response = (await client.request(methods.client.session.requestPermission, {
      sessionId: session.id,
      toolCall: {
        toolCallId,
        title: spec.title,
        kind: spec.kind,
        rawInput: spec.rawInput,
        content: spec.content ?? [],
        _meta: { locus: { tool: spec.tool, reason, rule } },
      },
      options: [
        { optionId: "allow_once", kind: "allow_once", name: "Yes" },
        {
          optionId: "allow_always",
          kind: "allow_always",
          name: `Yes, and don't ask again for ${rule}`,
        },
        {
          optionId: "reject_once",
          kind: "reject_once",
          name: "No, and tell the agent what to do instead",
        },
      ],
    } as never)) as Json;
    const outcome = (response["outcome"] ?? {}) as Json;
    if (outcome["outcome"] !== "selected")
      return { allowed: false, feedback: null, cancelled: true };
    if (outcome["optionId"] === "allow_always") session.allowed.add(rule);
    if (outcome["optionId"] === "allow_once" || outcome["optionId"] === "allow_always")
      return { allowed: true };
    const locus = ((response["_meta"] as Json | undefined)?.["locus"] ?? {}) as Json;
    const feedback =
      typeof locus["feedback"] === "string" && locus["feedback"] !== "" ? locus["feedback"] : null;
    return { allowed: false, feedback, cancelled: false };
  };

  const stopReason = (session: Session): Json => ({
    stopReason: session.cancelled ? "cancelled" : "end_turn",
  });

  const scenarios: Record<
    string,
    (client: AgentContext, session: Session, text: string) => Promise<Json>
  > = {
    async edit(client, session) {
      if (
        await think(
          client,
          session,
          "The refresh call renews the cookie but not the row. One line fixes it.",
        )
      )
        return stopReason(session);
      const diff = {
        type: "diff",
        path: `${session.cwd}/src/auth/session.py`,
        oldText: OLD_FILE,
        newText: NEW_FILE,
      };
      const spec: CallSpec = {
        title: "Edit(src/auth/session.py)",
        kind: "edit",
        tool: "edit",
        rawInput: { path: "src/auth/session.py" },
        content: [diff],
      };
      const id = await startCall(client, session, spec);
      const decision = await permit(
        client,
        session,
        id,
        spec,
        "Edit(src/auth/session.py)",
        "changes a file",
      );
      if (!decision.allowed) {
        await endCall(client, session, id, {
          status: "failed",
          summary: decision.feedback === "plan mode" ? "Plan mode" : "Declined",
          content: [],
        });
        if (decision.cancelled || decision.feedback === null) return { stopReason: "cancelled" };
        await say(client, session, `Understood: ${decision.feedback}. I left the file as it was.`);
        return stopReason(session);
      }
      await pause(session, delay * 4);
      await endCall(client, session, id, {
        status: "completed",
        summary: "Updated 2 lines",
        content: [diff],
      });
      await usage(client, session, 180);
      await say(
        client,
        session,
        "Done. `refresh()` now renews the session row together with the cookie.",
      );
      return stopReason(session);
    },

    async write(client, session) {
      const diff = {
        type: "diff",
        path: `${session.cwd}/notes/todo.md`,
        oldText: null,
        newText: "# To do\n\n- renew the session row\n- add a test\n",
      };
      const spec: CallSpec = {
        title: "Write(notes/todo.md)",
        kind: "edit",
        tool: "write",
        rawInput: { path: "notes/todo.md" },
        content: [diff],
      };
      const id = await startCall(client, session, spec);
      const decision = await permit(
        client,
        session,
        id,
        spec,
        "Write(notes/todo.md)",
        "creates a file",
      );
      if (!decision.allowed) {
        await endCall(client, session, id, {
          status: "failed",
          summary: decision.feedback === "plan mode" ? "Plan mode" : "Declined",
          content: [],
        });
        if (decision.cancelled || decision.feedback === null) return { stopReason: "cancelled" };
        await say(client, session, `Understood: ${decision.feedback}. I did not create the file.`);
        return stopReason(session);
      }
      await endCall(client, session, id, {
        status: "completed",
        summary: "Wrote 4 lines",
        content: [diff],
      });
      await say(client, session, "Created `notes/todo.md`.");
      return stopReason(session);
    },

    async bash(client, session) {
      const spec: CallSpec = {
        title: "Bash(npm test)",
        kind: "execute",
        tool: "bash",
        rawInput: { command: "npm test" },
        content: [textContent("npm test")],
      };
      const id = await startCall(client, session, spec);
      const decision = await permit(client, session, id, spec, "npm test", "runs a command");
      if (!decision.allowed) {
        await endCall(client, session, id, { status: "failed", summary: "Declined", content: [] });
        if (decision.cancelled || decision.feedback === null) return { stopReason: "cancelled" };
        await say(client, session, `I did not run it: ${decision.feedback}.`);
        return stopReason(session);
      }
      const lines: string[] = [];
      for (let index = 1; index <= 60; index += 1) {
        lines.push(`test ${String(index).padStart(2, "0")} ... ok`);
        if (index % 10 === 0) {
          if (await pause(session, delay * 2)) {
            await endCall(client, session, id, { status: "failed", summary: "Interrupted" });
            return stopReason(session);
          }
          await update(client, session, {
            sessionUpdate: "tool_call_update",
            toolCallId: id,
            content: [textContent(lines.join("\n"))],
          });
        }
      }
      lines.push("60 passed in 2.3s");
      await endCall(client, session, id, {
        status: "completed",
        summary: "exit 0 · 2.3s",
        content: [textContent(lines.join("\n"))],
        durationMs: 2300,
      });
      await usage(client, session, 90);
      await say(client, session, "All 60 tests pass.");
      return stopReason(session);
    },

    async plan(client, session) {
      const entries = [
        { content: "Read the session module", status: "pending", priority: "high" },
        { content: "Renew the row in refresh()", status: "pending", priority: "high" },
        { content: "Run the tests", status: "pending", priority: "medium" },
      ];
      const publish = (active: number): Promise<void> =>
        update(client, session, {
          sessionUpdate: "plan",
          entries: entries.map((entry, index) => ({
            ...entry,
            status: index < active ? "completed" : index === active ? "in_progress" : "pending",
          })),
        });
      const steps: CallSpec[] = [
        {
          title: "Read(src/auth/session.py)",
          kind: "read",
          tool: "read",
          rawInput: { path: "src/auth/session.py" },
        },
        {
          title: "Grep(expires_at)",
          kind: "search",
          tool: "grep",
          rawInput: { pattern: "expires_at" },
        },
        {
          title: "Glob(tests/**/*.py)",
          kind: "search",
          tool: "glob",
          rawInput: { pattern: "tests/**/*.py" },
        },
      ];
      const summaries = ["Read 86 lines", "Found 4 matches", "Found 2 files"];
      for (let index = 0; index < steps.length; index += 1) {
        await publish(index);
        const id = await startCall(client, session, steps[index]!);
        if (await pause(session, delay * 8)) {
          await endCall(client, session, id, { status: "failed", summary: "Interrupted" });
          return stopReason(session);
        }
        await endCall(client, session, id, {
          status: "completed",
          summary: summaries[index]!,
          content: [
            textContent(
              "def refresh(session):\n    session.cookie = sign(session.id)\n    return session",
            ),
          ],
        });
      }
      await publish(steps.length);
      await say(client, session, "The plan is complete: three steps, all done.");
      return stopReason(session);
    },

    async task(client, session) {
      const parentSpec: CallSpec = {
        title: "Task(Map the auth module)",
        kind: "other",
        tool: "task",
        rawInput: { description: "Map the auth module" },
      };
      const parent = await startCall(client, session, parentSpec);
      const children: CallSpec[] = [
        { title: "Glob(src/auth/*.py)", kind: "search", tool: "glob", rawInput: {} },
        { title: "Read(src/auth/login.py)", kind: "read", tool: "read", rawInput: {} },
        { title: "Read(src/auth/session.py)", kind: "read", tool: "read", rawInput: {} },
        { title: "Grep(refresh)", kind: "search", tool: "grep", rawInput: {} },
        { title: "Read(src/auth/tokens.py)", kind: "read", tool: "read", rawInput: {} },
      ];
      for (const child of children) {
        const id = await startCall(client, session, { ...child, parent, agentName: "explorer" });
        if (await pause(session, delay * 5)) {
          await endCall(client, session, id, { status: "failed", summary: "Interrupted" });
          await endCall(client, session, parent, { status: "failed", summary: "Interrupted" });
          return stopReason(session);
        }
        await update(client, session, {
          sessionUpdate: "tool_call_update",
          toolCallId: id,
          status: "completed",
          _meta: {
            locus: { summary: "ok", parentToolCallId: parent, agent: "explorer", durationMs: 12 },
          },
        });
      }
      await endCall(client, session, parent, {
        status: "completed",
        summary: "Mapped 3 files",
        content: [
          textContent("login.py issues the cookie; session.py owns the row; tokens.py signs both."),
        ],
        durationMs: 950,
      });
      await say(
        client,
        session,
        "The subagent mapped the auth module: three files, one shared signer.",
      );
      return stopReason(session);
    },

    async ask(client, session) {
      if (!askUser) {
        await say(client, session, "This client did not declare `askUser`, so I cannot ask.");
        return stopReason(session);
      }
      const id = await startCall(client, session, {
        title: "AskUser(2 questions)",
        kind: "other",
        tool: "ask_user",
        rawInput: {},
      });
      const questions = [
        {
          question: "Which test runner should the project use?",
          header: "Runner",
          multiSelect: false,
          options: [
            { label: "pytest", description: "The default for Python projects" },
            { label: "unittest", description: "Standard library only" },
          ],
        },
        {
          question: "Which checks should run before a commit?",
          header: "Checks",
          multiSelect: true,
          options: [
            { label: "lint", description: "ruff check" },
            { label: "types", description: "mypy --strict" },
            { label: "tests", description: "the fast suite" },
          ],
        },
      ];
      const answer = await client.request<Json>("_locus/ask_user", {
        sessionId: session.id,
        toolCallId: id,
        questions,
      });
      if (answer["cancelled"] === true) {
        await endCall(client, session, id, { status: "failed", summary: "Declined" });
        await say(client, session, "No answer given; I will not guess.");
        return stopReason(session);
      }
      // One answer per question, in the order the questions were asked.
      const answers = Array.isArray(answer["answers"]) ? (answer["answers"] as unknown[]) : [];
      await endCall(client, session, id, {
        status: "completed",
        summary: `${answers.length} answers`,
      });
      const lines = questions.map(
        (entry, index) => `- ${entry.question} → **${asText(answers[index])}**`,
      );
      await say(client, session, `You answered:\n\n${lines.join("\n")}\n`);
      return stopReason(session);
    },

    async error(client, session) {
      await say(client, session, "Calling the model");
      // As the engine does: the message goes out as a notice and in the result.
      const message = "The model request failed: 503 Service Unavailable";
      await update(client, session, {
        sessionUpdate: "notice",
        severity: "error",
        title: "The turn failed",
        description: message,
      });
      return { stopReason: "end_turn", _meta: { locus: { error: message } } };
    },

    async crash() {
      const die = (): void => {
        process.stderr.write(
          'Traceback (most recent call last):\n  File "engine.py", line 42, in run\nRuntimeError: mock engine crashed on purpose\n',
        );
        process.exit(3);
      };
      (options.onCrash ?? die)();
      return new Promise<Json>(() => {});
    },

    async slow(client, session) {
      const id = await startCall(client, session, {
        title: "Bash(sleep 30)",
        kind: "execute",
        tool: "bash",
        rawInput: { command: "sleep 30" },
        content: [textContent("sleep 30")],
      });
      while (!(await pause(session, 250))) {
        // Runs until the client cancels.
      }
      await endCall(client, session, id, { status: "failed", summary: "Interrupted" });
      return { stopReason: "cancelled" };
    },

    async answer(client, session, text) {
      if (text.startsWith("/")) {
        await say(client, session, `Ran the engine command \`${text.split(/\s+/)[0]}\`.`);
        return stopReason(session);
      }
      if (
        await think(
          client,
          session,
          "The question is about session handling. The cookie and the row have separate lifetimes; I should check where each is renewed.",
        )
      )
        return stopReason(session);
      await usage(client, session, 60);
      if (await say(client, session, ANSWER)) return stopReason(session);
      await usage(client, session, 420);
      return stopReason(session);
    },
  };
  const aliases: Record<string, string> = {
    run: "bash",
    todo: "plan",
    explore: "task",
  }; /** Three subagents at work at the same time, long enough for the keys to be tried. */
  scenarios["swarm"] = async (client, session) => {
    const parts = ["Map the parser", "Map the lexer", "Map the printer"];
    const worked = await Promise.all(
      parts.map(async (part, index) => {
        const parent = await startCall(client, session, {
          title: `Task(${part})`,
          kind: "other",
          tool: "task",
          rawInput: { description: part },
        });
        // The lexer's subagent changes a file first: the view of its calls has the change under it.
        if (index === 1) {
          const edit = await startCall(client, session, {
            title: "Edit(src/lexer/tokens.py)",
            kind: "edit",
            tool: "edit",
            rawInput: { path: "src/lexer/tokens.py" },
            parent,
            agentName: "explorer",
          });
          await endCall(client, session, edit, {
            status: "completed",
            summary: "Updated 1 line",
            content: [
              {
                type: "diff",
                path: `${session.cwd}/src/lexer/tokens.py`,
                oldText: "def tokens(text):\n    return text.split()\n",
                newText: "def tokens(text):\n    return text.split(None)\n",
              },
            ],
          });
        }
        for (let step = 1; step <= 6; step += 1) {
          const id = await startCall(client, session, {
            title: `Read(src/${part.split(" ")[2]}/file${step}.py)`,
            kind: "read",
            tool: "read",
            rawInput: {},
            parent,
            agentName: "explorer",
          });
          const stopped = await new Promise<boolean>((resolve) =>
            setTimeout(
              () => {
                resolve(session.cancelled);
              },
              delay * (150 + index * 30),
            ),
          );
          await endCall(client, session, id, {
            status: stopped ? "failed" : "completed",
            summary: stopped ? "Interrupted" : "ok",
          });
          if (stopped) {
            await endCall(client, session, parent, { status: "failed", summary: "Interrupted" });
            return false;
          }
        }
        await endCall(client, session, parent, {
          status: "completed",
          summary: `Mapped ${part.split(" ")[2]}`,
          content: [textContent(`The ${part.split(" ")[2]} has six files.`)],
          durationMs: 3000,
        });
        return true;
      }),
    );
    if (worked.every(Boolean)) await say(client, session, "All three parts reported.");
    return stopReason(session);
  };

  const LOOP_TITLE = "Loop w1 (every 5m)";
  /** Asks the client for the next round of the loop, once this turn's answer is out. */
  const askForRound = (client: AgentContext, session: Session, prompt: string): void => {
    const wakeId = `w1.${(counter += 1)}`;
    session.rounds.set(wakeId, prompt);
    setTimeout(() => {
      void client
        .notify("_locus/wake", { sessionId: session.id, wakeId, title: LOOP_TITLE } as never)
        .catch(() => {});
    }, delay);
  };
  scenarios["loop"] = async (client, session, text) => {
    const prompt = text.replace(/^\S+\s*/, "") || "check the build";
    await update(client, session, {
      sessionUpdate: "notice",
      severity: "info",
      title: `${LOOP_TITLE} started`,
      description: "/loop stop w1 ends it.",
    });
    if (await say(client, session, `Round 1 of: ${prompt}`)) return stopReason(session);
    askForRound(client, session, prompt);
    return stopReason(session);
  };
  scenarios["suggest"] = async (client, session) => {
    if (await say(client, session, "The parser is fixed. Want me to run the tests?"))
      return stopReason(session);
    // Sent once the turn has ended, the way the engine sends it.
    setTimeout(() => {
      void client
        .notify("_locus/suggestion", {
          sessionId: session.id,
          text: "yes, run the tests",
        } as never)
        .catch(() => {});
    }, delay);
    return stopReason(session);
  };
  scenarios["unloop"] = async (client, session) => {
    for (const wakeId of session.rounds.keys()) {
      await client.notify("_locus/wake", {
        sessionId: session.id,
        wakeId,
        title: LOOP_TITLE,
        withdrawn: true,
      } as never);
    }
    session.rounds.clear();
    await update(client, session, {
      sessionUpdate: "notice",
      severity: "info",
      title: `Stopped ${LOOP_TITLE}`,
      description: "",
    });
    return stopReason(session);
  };
  /** The turn a wake asked for: what started it, its prompt, then the answer. */
  const runRound = async (
    client: AgentContext,
    session: Session,
    wakeId: string,
  ): Promise<Json> => {
    const prompt = session.rounds.get(wakeId);
    session.rounds.delete(wakeId);
    if (prompt === undefined) return stopReason(session);
    await update(client, session, {
      sessionUpdate: "notice",
      severity: "info",
      title: LOOP_TITLE,
      description: "/loop stop w1 ends it.",
    });
    await update(client, session, {
      sessionUpdate: "user_message_chunk",
      content: { type: "text", text: prompt },
      messageId: `wake-${wakeId}`,
    });
    await say(client, session, `Another round of: ${prompt}`);
    return stopReason(session);
  };

  const replay = async (client: AgentContext, session: Session): Promise<void> => {
    const message = (kind: string, text: string, messageId: string): Promise<void> =>
      update(client, session, { sessionUpdate: kind, content: { type: "text", text }, messageId });
    await message("user_message_chunk", "why does the login test fail on CI?", "replay-u1");
    await message("agent_message_chunk", "The test depends on the wall clock. ", "replay-a1");
    await message("agent_message_chunk", "I froze the time in the fixture.", "replay-a1");
    const id = "replay-call-1";
    await update(client, session, {
      sessionUpdate: "tool_call",
      toolCallId: id,
      title: "Edit(tests/test_login.py)",
      kind: "edit",
      status: "pending",
      rawInput: {},
      content: [],
      _meta: { locus: { tool: "edit" } },
    });
    await update(client, session, {
      sessionUpdate: "tool_call_update",
      toolCallId: id,
      status: "completed",
      content: [
        {
          type: "diff",
          path: `${session.cwd}/tests/test_login.py`,
          oldText: "def test_login():\n    assert login()\n",
          newText: "def test_login(frozen_time):\n    assert login()\n",
        },
      ],
      _meta: { locus: { summary: "Updated 1 line" } },
    });
    await message("user_message_chunk", "thanks, run it again", "replay-u2");
    await message("agent_message_chunk", "It passes now: **1 passed**.", "replay-a2");
  };

  const announce = (client: AgentContext, session: Session): void => {
    // After the response, as the contract says.
    setTimeout(() => {
      void update(client, session, {
        sessionUpdate: "available_commands_update",
        availableCommands: COMMANDS,
      }).catch(() => {});
    }, 0);
  };

  const any = <T>(value: unknown): T => value as T;

  return agent({ name: "locus-code-mock" })
    .onRequest(methods.agent.initialize, ({ params }) => {
      const meta = params.clientCapabilities?._meta ?? {};
      askUser = ((meta["locus"] ?? {}) as Json)["askUser"] === true;
      return any({
        protocolVersion: 1,
        agentInfo: { name: "locus-code", title: "Locus Code (mock engine)", version: "0.0.0-mock" },
        agentCapabilities: {
          loadSession: true,
          promptCapabilities: { image: true, embeddedContext: true },
          sessionCapabilities: { list: {}, resume: {}, close: {} },
          _meta: { locus: { engine: "0.0.0-mock", sdk: "mock" } },
        },
      });
    })
    .onRequest(methods.agent.session.new, ({ params, client }) => {
      const session = openSession(`mock-${(counter += 1)}`, params.cwd, params._meta);
      announce(client, session);
      return any({
        sessionId: session.id,
        modes: modes(session),
        configOptions: configOptions(session),
        _meta: { locus: status(session) },
      });
    })
    .onRequest(methods.agent.session.load, async ({ params, client }) => {
      if (
        !MOCK_SESSIONS.some((known) => known.sessionId === params.sessionId) &&
        !sessions.has(params.sessionId)
      ) {
        throw RequestError.sessionNotFound(params.sessionId);
      }
      const session =
        sessions.get(params.sessionId) ?? openSession(params.sessionId, params.cwd, params._meta);
      await replay(client, session);
      announce(client, session);
      return any({
        modes: modes(session),
        configOptions: configOptions(session),
        _meta: { locus: status(session) },
      });
    })
    .onRequest(methods.agent.session.resume, ({ params, client }) => {
      const session =
        sessions.get(params.sessionId) ?? openSession(params.sessionId, params.cwd, params._meta);
      announce(client, session);
      return any({
        modes: modes(session),
        configOptions: configOptions(session),
        _meta: { locus: status(session) },
      });
    })
    .onRequest(methods.agent.session.list, ({ params }) => {
      const now = Date.now();
      return any({
        sessions: MOCK_SESSIONS.map((known) => ({
          sessionId: known.sessionId,
          cwd: params.cwd ?? "/",
          title: known.title,
          updatedAt: new Date(now - known.minutesAgo * 60_000).toISOString(),
          _meta: { locus: { model: MOCK_MODELS[0]!.value, turns: known.turns } },
        })),
      });
    })
    .onRequest(methods.agent.session.close, ({ params }) => {
      const session = sessions.get(params.sessionId);
      if (session) {
        session.cancelled = true;
        session.wake?.();
        sessions.delete(params.sessionId);
      }
      return {};
    })
    .onRequest(methods.agent.session.setMode, async ({ params, client }) => {
      const session = requireSession(params.sessionId);
      if (!MOCK_MODES.some((mode) => mode.id === params.modeId))
        throw RequestError.invalidParams(undefined, `unknown mode: ${params.modeId}`);
      session.mode = params.modeId;
      await update(client, session, {
        sessionUpdate: "current_mode_update",
        currentModeId: session.mode,
      });
      return {};
    })
    .onRequest(methods.agent.session.setConfigOption, async ({ params, client }) => {
      const session = requireSession(params.sessionId);
      const value = String(params.value);
      if (params.configId === "suggestions") {
        session.suggestions = value;
        await update(client, session, {
          sessionUpdate: "config_option_update",
          configOptions: configOptions(session),
        });
        await update(client, session, {
          sessionUpdate: "notice",
          severity: "info",
          title: value === "off" ? "Suggestions off" : `Suggestions by ${value}`,
        });
        return any({ configOptions: configOptions(session) });
      }
      if (params.configId === "effort") {
        if (!MOCK_EFFORTS.some((effort) => effort.value === value))
          throw RequestError.invalidParams(undefined, `${value} is not an effort level`);
        session.effort = value;
        await update(client, session, {
          sessionUpdate: "config_option_update",
          configOptions: configOptions(session),
        });
        // As the engine does: it says what now holds.
        await update(client, session, {
          sessionUpdate: "notice",
          severity: "info",
          title: value === "default" ? "Effort is the provider default" : `Effort is now ${value}`,
          description:
            value === "default" ? "" : `It is kept for later sessions on ${session.model}.`,
        });
        return any({ configOptions: configOptions(session) });
      }
      if (params.configId !== "model" || !MOCK_MODELS.some((model) => model.value === value)) {
        throw RequestError.invalidParams(undefined, `unknown model: ${value}`);
      }
      session.model = value;
      await update(client, session, {
        sessionUpdate: "config_option_update",
        configOptions: configOptions(session),
      });
      return any({ configOptions: configOptions(session) });
    })
    .onNotification(methods.agent.session.cancel, ({ params }) => {
      const session = sessions.get(params.sessionId);
      if (!session) return;
      session.cancelled = true;
      session.wake?.();
    })
    .onRequest(methods.agent.session.prompt, async ({ params, client }) => {
      const session = requireSession(params.sessionId);
      session.cancelled = false;
      session.turns += 1;
      const wakeId = (params._meta?.["locus"] as Json | undefined)?.["wake"];
      if (typeof wakeId === "string") return any(await runRound(client, session, wakeId));
      const text = params.prompt
        .map((block) => (block.type === "text" ? block.text : ""))
        .join("")
        .trim();
      const word = (text.split(/\s+/)[0] ?? "").toLowerCase();
      const name = aliases[word] ?? word;
      const run =
        Object.prototype.hasOwnProperty.call(scenarios, name) && name !== "answer"
          ? scenarios[name]!
          : scenarios["answer"]!;
      const links = params.prompt.filter((block) => block.type === "resource_link");
      if (links.length > 0) {
        await update(client, session, {
          sessionUpdate: "notice",
          severity: "info",
          title: "Attached",
          description: links.map((block) => block.uri).join(", "),
        });
      }
      const pictures = params.prompt.flatMap((block) => (block.type === "image" ? [block] : []));
      if (pictures.length > 0) {
        // What arrived, as a person would check it: the type and the size of each picture.
        const described = pictures.map(
          (block) => `${block.mimeType} ${Buffer.from(block.data, "base64").length} bytes`,
        );
        await update(client, session, {
          sessionUpdate: "notice",
          severity: "info",
          title:
            pictures.length === 1 ? "1 picture received" : `${pictures.length} pictures received`,
          description: described.join(", "),
        });
      }
      return any(await run(client, session, text));
    })
    .onRequest(
      "_locus/status",
      (value) => value as Json,
      ({ params }) => status(requireSession(String(params["sessionId"]))),
    )
    .onRequest(
      "_locus/files",
      (value) => value as Json,
      ({ params }) => {
        const query = asText(params["query"]).toLowerCase();
        const limit = typeof params["limit"] === "number" ? params["limit"] : 8;
        const matches = MOCK_FILES.filter((file) => file.toLowerCase().includes(query));
        // Best match first: a match in the file name beats one in the directory.
        matches.sort(
          (a, b) =>
            Number(!a.split("/").pop()!.toLowerCase().includes(query)) -
            Number(!b.split("/").pop()!.toLowerCase().includes(query)),
        );
        return { files: matches.slice(0, limit) };
      },
    )
    .onRequest(
      "_locus/shell",
      (value) => value as Json,
      async ({ params }) => {
        const session = requireSession(String(params["sessionId"]));
        const command = asText(params["command"]);
        await pause(session, delay * 3);
        if (command.startsWith("false") || command.includes("exit 1"))
          return { exitCode: 1, output: `${command}: failed\n`, timedOut: false };
        if (command === "ls")
          return {
            exitCode: 0,
            output: "README.md\ndocs\npackage.json\nsrc\ntests\n",
            timedOut: false,
          };
        return { exitCode: 0, output: `ran: ${command}\n`, timedOut: false };
      },
    )
    .onRequest(
      "_locus/compact",
      (value) => value as Json,
      ({ params }) => {
        const session = requireSession(String(params["sessionId"]));
        const before = session.used;
        // Scripted: these instructions stand for a conversation too short to summarize.
        if (params["instructions"] === "nothing-to-do") {
          return {
            before,
            after: before,
            compacted: false,
            reason: "The conversation is too short to summarize.",
          };
        }
        session.used = Math.max(400, Math.round(before / 5));
        return { before, after: session.used, compacted: true };
      },
    )
    .onRequest(
      "_locus/audit",
      (value) => value as Json,
      ({ params }) => {
        requireSession(String(params["sessionId"]));
        const records = Array.from({ length: 3 }, (_, index) => ({
          seq: index + 1,
          tool: "bash",
          decision: "allow",
          rule: "npm test",
        }));
        return { records, verified: true, path: "~/.locus/audit/mock.jsonl" };
      },
    );
}

/** Serves the mock agent over a message stream; returns when the peer closes. */
export function serveMock(stream: Stream, options: MockOptions = {}): Promise<void> {
  return createMockAgent(options).connect(stream).closed;
}

function isMain(): boolean {
  const entry = process.argv[1];
  if (!entry) return false;
  try {
    return import.meta.url === pathToFileURL(entry).href;
  } catch {
    return false;
  }
}

if (isMain()) {
  const delayArg = process.argv.indexOf("--delay");
  const delay = delayArg !== -1 ? Number(process.argv[delayArg + 1]) : undefined;
  const stream = ndJsonStream(
    Writable.toWeb(process.stdout) as WritableStream<Uint8Array>,
    Readable.toWeb(process.stdin),
  );
  process.stderr.write("mock engine ready\n");
  void serveMock(stream, { delay: Number.isFinite(delay) ? delay : undefined }).then(() =>
    process.exit(0),
  );
}
