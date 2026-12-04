import { createFileRoute } from "@tanstack/react-router";
import { AiWorkspace } from "@/components/cp/AiWorkspace";
import { meta } from "@/components/cp/meta";
export const Route = createFileRoute("/ai")({
  head: () => meta("AI", "CrossPanel AI Hub — Local runtimes (Ollama & AGY), cloud API providers (ChatGPT, Claude, DeepSeek, Gemini), live server tools, skills, quota, and ChatOps."),
  component: AiWorkspace,
});