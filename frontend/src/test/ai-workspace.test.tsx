import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { AiWorkspace } from "@/components/cp/AiWorkspace";

if (typeof globalThis.ResizeObserver === "undefined") {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
}

describe("AiWorkspace", () => {
  it("renders AI Hub header, status strip, and all 6 tabs", () => {
    render(<AiWorkspace />);
    expect(screen.getByRole("heading", { name: "AI Hub" })).toBeInTheDocument();
    for (const tabName of ["Chat", "Connect & Models", "Skills", "Quota", "ChatOps", "Settings"]) {
      expect(screen.getByRole("tab", { name: tabName })).toBeInTheDocument();
    }
  });

  it("renders local runtime install controls for Ollama and AGY in Connect & Models", () => {
    render(<AiWorkspace />);
    fireEvent.click(screen.getByRole("tab", { name: "Connect & Models" }));
    expect(screen.getByRole("heading", { name: "Ollama Local LLM Engine" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Antigravity CLI (agy)" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Install Ollama/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Install AGY/i })).toBeInTheDocument();
  });

  it("opens Connect AI Provider modal with API configuration fields", () => {
    render(<AiWorkspace />);
    fireEvent.click(screen.getByRole("button", { name: /Connect API/i }));
    expect(screen.getByRole("heading", { name: "Connect AI Provider" })).toBeInTheDocument();
    expect(screen.getByLabelText(/Display Name/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/API Base URL/i)).toBeInTheDocument();
  });

  it("switches through Skills, Quota, ChatOps, and Settings tabs cleanly", () => {
    render(<AiWorkspace />);
    fireEvent.click(screen.getByRole("tab", { name: "Skills" }));
    expect(screen.getByRole("button", { name: /New Skill/i })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "Quota" }));
    expect(screen.getByText("Messages Today")).toBeInTheDocument();
    expect(screen.getByText("Monthly Tokens")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "ChatOps" }));
    expect(screen.getByRole("heading", { name: "ChatOps Integrations" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "Settings" }));
    expect(screen.getByRole("button", { name: /Save AI Settings/i })).toBeInTheDocument();
  });
});
