#!/usr/bin/env python3
"""Run RAGAS evaluation on a test set."""

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from grad_assistant.api.dependencies import get_agent, get_retriever, get_semantic_cache
from grad_assistant.config import get_settings


async def main():
    settings = get_settings()
    test_set_path = settings.processed_dir / "test_set.json"
    if not test_set_path.exists():
        test_set_path = Path("data/eval/test_set.json")
    await get_semantic_cache().ensure_ready()

    if not test_set_path.exists():
        print(f"No test set found at {test_set_path}")
        print("Create a test_set.json with format:")
        print('[{"question": "...", "ground_truth": "...", "contexts": ["..."]}]')
        return

    test_set = json.loads(test_set_path.read_text())
    agent = get_agent()
    retriever = get_retriever()

    results = []
    for i, item in enumerate(test_set):
        question = item["question"]
        print(f"[{i+1}/{len(test_set)}] {question[:80]}...")

        # Get agent response
        agent_result = await agent.ainvoke({"question": question, "retry_count": 0})

        # Get retrieval results for context evaluation
        retrieval_results = await retriever.retrieve(question)
        contexts = [r.chunk.enriched_content for r in retrieval_results]

        results.append({
            "question": question,
            "answer": agent_result.get("answer", ""),
            "contexts": contexts,
            "ground_truth": item.get("ground_truth", ""),
        })

    # Save results
    output_path = settings.processed_dir / "eval_results.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(results, indent=2))
    print(f"\nResults saved to {output_path}")
    print(f"Total questions evaluated: {len(results)}")

    # If ragas is installed, compute metrics
    try:
        from datasets import Dataset
        from ragas import evaluate
        from ragas.metrics import answer_relevancy, context_precision, context_recall, faithfulness

        dataset = Dataset.from_list(results)
        score = evaluate(
            dataset,
            metrics=[faithfulness, answer_relevancy, context_precision, context_recall],
        )
        print("\n--- RAGAS Metrics ---")
        for metric, value in score.items():
            print(f"  {metric}: {value:.4f}")
    except ImportError:
        print("\nInstall ragas for automated metrics: pip install 'grad-assistant[eval]'")


if __name__ == "__main__":
    asyncio.run(main())
