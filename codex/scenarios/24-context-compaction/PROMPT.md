Keep a long, tool-heavy Locus run inside a small context window, offline.

1. Write `log_reader.py`: a tool `read_log(shard: int)` that returns about 4,800 characters of
   log text for the shard (repeat a line such as `ERROR timeout contacting db-07;`), and
   `build(model) -> Agent` with `max_iterations=12` and
   `conversation_manager=TieredCompaction([ClearToolResults(trigger=0.5, keep_tokens=500)],
   context_length=6000)`. Expose `async def run(model)` that streams
   `agent.run("Summarise the log.")` and returns `(compactions, message)`: the `CompactionEvent`s
   it saw and the final message from the `TerminateEvent`.
2. Write `test_log_reader.py` on `ScriptedModel(turns, context_window=6000)` where the turns read
   shards 0 to 5 and then answer `db-07 timed out in every shard.`: at least one
   `CompactionEvent` has the tier `clear_tool_results`, and each has `tokens_after` below
   `tokens_before`; the message is the scripted answer; in the last request the model received
   (`model.received_messages[-1]`), the newest tool result still holds its log text and at least
   one older tool result is a stub of under 300 characters.
3. Run the tests; all must pass.
