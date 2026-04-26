---
title: Original Project Proposal (historical)
---

!!! warning "This is the original university-facing proposal. It is preserved for context but does not reflect the shipped system."
    The proposal listed email auto-reply as future work — it ships today. The proposal also did not anticipate the home-server / self-hosted deployment, the Llama 4 Maverick switch, or the semantic Q→A cache. See [Plan vs Reality](deviations.md) for the full set of decisions.

# Project Proposal: AI-Powered Graduate Admissions Assistant for the University of Southern Mississippi

## Problem Statement

Graduate coordinators at the University of Southern Mississippi spend a significant portion of their time responding to repetitive inquiries from prospective students. These questions — about admission requirements, application deadlines, degree options, funding opportunities, and program-specific details — are important but largely predictable. The same information exists on the university website, in program handbooks, and in the graduate catalog, yet students still email coordinators because finding the right answer across scattered sources is difficult.

This project proposes an intelligent chatbot that can answer these questions accurately and instantly, drawing directly from official university sources. The goal is not to replace human interaction entirely, but to handle the routine inquiries that consume coordinator time, freeing them to focus on advising that genuinely requires a human touch.

## Proposed Solution

We will build a conversational AI assistant specifically trained on USM's graduate admissions content. Unlike generic chatbots that often produce unreliable answers, this system uses a technique called Retrieval-Augmented Generation (RAG) — meaning it retrieves relevant information from official university documents before generating a response. It never "makes up" answers; every response is grounded in actual USM content.

### How It Works

The system operates in four stages:

1. **Data Collection**: We crawl the USM website and parse relevant PDF documents (graduate catalog, program handbooks, admissions pages, FAQ sections) to build a comprehensive knowledge base of graduate admissions information.

2. **Intelligent Retrieval**: When a student asks a question, the system searches this knowledge base using multiple retrieval strategies simultaneously — semantic understanding (grasping what the student means) and keyword matching (catching specific program names, course codes, and deadlines). A reranking step then selects the most relevant passages.

3. **Answer Generation**: A large language model reads the retrieved passages and generates a clear, conversational answer. Critically, the system evaluates whether the retrieved information actually addresses the question. If it does not, the system reformulates its search rather than guessing.

4. **Validation**: Before delivering the response, the system checks that its answer is faithful to the source material. If it cannot provide a confident, grounded answer, it directs the student to contact the appropriate coordinator directly.

### What Makes This Different from a Simple Chatbot

Most chatbot solutions either rely on rigid keyword matching (frustrating for users) or unconstrained language models (prone to hallucination). Our approach combines the flexibility of natural language understanding with the reliability of document-grounded responses. Specifically:

- **Self-correcting retrieval**: The system does not just return whatever it finds first. It evaluates the quality of retrieved documents and retries with a reformulated query if the initial results are insufficient.
- **Hybrid search**: Combining semantic search with keyword matching ensures the system catches both conceptual relevance and specific terms like program names or deadlines.
- **Adaptive routing**: Simple, frequently asked questions get instant responses from cached content. Complex or multi-part questions receive a more thorough, multi-step retrieval process.
- **Honest uncertainty**: When the system cannot find a reliable answer, it says so and provides the appropriate contact information rather than fabricating a response.

## Technical Approach

The system is built in Python and runs as a containerized application using Docker, making it straightforward to deploy on university infrastructure or a cloud environment.

### Core Components

**Data Ingestion Pipeline**
- Automated web crawler configured for usm.edu that collects graduate admissions pages, program descriptions, and FAQ content
- PDF parser for extracting text from graduate catalogs and program handbooks
- Text processing pipeline that cleans, segments, and enriches the collected content for optimal retrieval

**Knowledge Base**
- Vector database (Qdrant) storing both semantic embeddings and sparse keyword representations of all ingested content
- Self-hosted embedding model (Nomic Embed Text) that converts text into searchable vector representations without requiring external API calls

**Conversational Agent**
- Built on LangGraph, a framework for constructing stateful AI workflows with decision-making capabilities
- Implements the Corrective RAG (CRAG) pattern — a published technique where the system evaluates retrieval quality and self-corrects before generating answers
- Language model layer is provider-agnostic: can run locally using open-source models (e.g., Llama, Mistral) or connect to commercial APIs (e.g., Claude, GPT-4) depending on quality and budget requirements

**API Layer**
- RESTful API built with FastAPI, supporting both synchronous requests and real-time streaming responses
- Designed for integration with existing university systems (website chat widget, email gateway, or student portal)

### Evaluation

The system includes a built-in evaluation framework using RAGAS (Retrieval Augmented Generation Assessment), an established methodology for measuring RAG system quality. We will evaluate on four dimensions:

- **Context Precision**: Are the retrieved documents relevant to the question?
- **Context Recall**: Did we retrieve all the necessary information?
- **Faithfulness**: Is the generated answer supported by the retrieved documents?
- **Answer Relevancy**: Does the answer actually address what the student asked?

A curated test set of real student questions (sourced from coordinator email patterns) will serve as our benchmark.

## Scope and Deliverables

### Phase 1 — Data Pipeline (Weeks 1-2)
- Web crawler and PDF parser configured for USM graduate content
- Cleaned, chunked, and indexed knowledge base in vector database
- Verification that all major graduate programs and admissions content are captured

### Phase 2 — Retrieval and Agent (Weeks 3-4)
- Hybrid retrieval system with reranking
- Conversational agent with self-correcting retrieval and answer validation
- System prompts tuned for USM-specific terminology and context

### Phase 3 — API and Integration (Week 5)
- REST API with chat endpoint
- Documentation for integration with university web properties
- Admin endpoint for triggering content re-indexing when university pages change

### Phase 4 — Evaluation and Refinement (Week 6)
- RAGAS evaluation on curated test set
- Identification and resolution of failure cases
- Performance benchmarking and optimization

### Future Work (Beyond Initial Scope)
- **Email auto-reply integration**: Connect to the coordinator email inbox to automatically draft responses to routine inquiries, with coordinator approval before sending
- **Multilingual support**: Handle inquiries from international students in their preferred language
- **Analytics dashboard**: Track common questions, identify content gaps on the university website, and provide insights on prospective student interests

## Resource Requirements

- **Compute**: A standard server or cloud instance with at least 16GB RAM. No GPU required for the base configuration (GPU optional for faster local language model inference).
- **Storage**: Approximately 10-20GB for the vector database and cached content.
- **External APIs**: Optional. The system can run entirely self-hosted using open-source models, or connect to commercial LLM APIs for higher response quality (estimated cost: $50-200/month depending on query volume).
- **Data Access**: Public USM web pages and publicly available PDF documents. No access to restricted student records or internal systems is needed.

## Expected Impact

Based on patterns observed in similar university deployments, we anticipate:

- Immediate, 24/7 responses to prospective student inquiries — no waiting for business hours or coordinator availability
- Reduction of 60-80% in routine email volume to graduate coordinators
- Consistent, accurate answers grounded in official university sources
- Improved prospective student experience during the admissions process
- Data-driven insights into what information prospective students are seeking most frequently
