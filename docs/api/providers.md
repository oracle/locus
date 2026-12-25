---
description: "API reference for capability providers: web search, web fetch, image generation, text-to-speech and speech recognition, each registered as an agent tool."
---

# Capability providers

Non-LLM provider Protocols — web search, web fetch, image generation,
text-to-speech, speech recognition. Setting any of them on
`AgentConfig` (`web_search=`, `web_fetch=`, `image_generator=`,
`speech_provider=`) auto-registers a matching `@tool` so the model
can call the capability the same way it calls any other tool.

For the concepts, start with [Multi-modal providers](../concepts/multi-modal-providers.md)
and [Tools](../concepts/tools.md).

For LLM providers, see [Models](models.md). For embedding providers
and vector stores, see [RAG](rag.md).

## Web search

::: locus.providers.web_search.BaseWebSearchProvider
::: locus.providers.web_search.OpenAISearchPreviewProvider

## Web fetch

`HTTPXWebFetcher` looks a name up once and sends the request to the address
it checked, on the first hop and on every redirect. It reads the body up to
`max_body_bytes`, counted after decompression, and `timeout_seconds` is the
time allowed for the whole fetch.

Pass `check_redirect=` to the fetcher, or to one `fetch` call, to decide each
redirect. It is called with the redirect's target before that address is
looked up or requested. A false result ends the fetch with a page whose text
names the address that was not followed.

::: locus.providers.web_fetch.BaseWebFetchProvider
::: locus.providers.web_fetch.HTTPXWebFetcher

## Image generation

::: locus.providers.image.BaseImageGenerationProvider
::: locus.providers.image.ImageResult

## Speech (TTS + ASR)

::: locus.providers.speech.BaseSpeechProvider
::: locus.providers.speech.SynthesizedAudio
::: locus.providers.speech.SpeechTranscript

## Shared types

::: locus.providers.types.SearchResult
::: locus.providers.types.WebPage
