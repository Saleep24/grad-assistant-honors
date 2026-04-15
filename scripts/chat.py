#!/usr/bin/env python3
"""Interactive CLI for asking questions to the grad assistant."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Prompt

from grad_assistant.api.dependencies import get_agent
from grad_assistant.config import get_settings

console = Console()


async def ask(agent, question: str) -> None:
    with console.status("[cyan]Thinking...", spinner="dots"):
        result = await agent.ainvoke({"question": question, "retry_count": 0})

    answer = result.get("answer", "(no answer)")
    sources = result.get("sources", [])
    confidence = result.get("confidence", 0.0)

    console.print()
    console.print(Panel(Markdown(answer), title="Answer", border_style="green"))

    if sources:
        console.print("[dim]Sources:[/dim]")
        for src in sources:
            console.print(f"  [dim]• {src}[/dim]")

    console.print(f"[dim]Confidence: {confidence:.2f}[/dim]")
    console.print()


async def main() -> None:
    settings = get_settings()

    console.print(
        Panel.fit(
            f"[bold]Graduate Admissions Assistant[/bold]\n"
            f"[dim]Model: {settings.llm_model}[/dim]\n"
            f"[dim]Mode:  {settings.retrieval_mode.upper()}[/dim]\n"
            f"[dim]Type a question, or 'exit' / 'quit' to leave.[/dim]",
            border_style="cyan",
        )
    )

    console.print("[cyan]Loading agent...[/cyan]")
    agent = get_agent()
    console.print("[green]Ready.[/green]\n")

    while True:
        try:
            question = Prompt.ask("[bold cyan]>[/bold cyan]")
        except (EOFError, KeyboardInterrupt):
            console.print("\n[dim]bye[/dim]")
            return

        question = question.strip()
        if not question:
            continue
        if question.lower() in {"exit", "quit", ":q"}:
            console.print("[dim]bye[/dim]")
            return

        try:
            await ask(agent, question)
        except Exception as e:
            console.print(f"[red]Error:[/red] {e}")


if __name__ == "__main__":
    asyncio.run(main())
