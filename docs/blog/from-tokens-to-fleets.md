# How much is a cheaper accelerator worth if the request has to queue?

A mixed Nvidia and Trainium fleet cost $25.70 over four simulated hours. An Nvidia-only fleet with the same freedom to rebalance cost $27.20. Both met the two-second deadline. The cheaper fleet had a held-out p95 of 1.540 seconds, versus 1.400 seconds for Nvidia only. The saving came with a measurable latency price.

We got that answer by replaying requests. At dispatch, the router knew the prompt length, an estimate of the output length, the work assigned to each worker and the completions it had observed. It had to choose a worker before learning the actual decode time. A long answer delayed the next request on that worker. A cheap instance ordered for the next slot took minutes to start. Those details affect which schedule wins. [The original comparison](../../README.md#reproduced-results)

## A forecast has to survive the allocator

The next question was what to do when users started asking for longer answers. Input tokens per second can stay flat while decode work rises. The controller began reading completed output and waiting requests at each boundary. In separate historical windows, carrying recent arrival rate and response length into the next-slot forecast cut output-rate error from about 203 to 135 tokens per second.

Then we transferred the controller to five simulated accelerator pools. The throughput-priced allocator missed every spike case across the tested seeds, strengths and durations. More accurate demand estimates still left a purchasing problem: two mixes with similar aggregate capacity can put very different queues in front of a long response.

We measured p95 against offered load separately for each pool and response-length bin. The allocator could then buy an integer mix using estimated safe request rates. With forecast and routing frozen, that change recovered 153 of 180 shorter-spike cases and 176 of 180 longer ones. Average spend also fell. Several strengths reuse each seed, so those case counts describe a sweep of 36 independent seeds. [Latency-versus-load experiment](../../README.md#latency-versus-load-for-five-accelerator-allocation)

## A cached prefix can change the destination and the bill

On a follow-up turn, the worker that handled the conversation may still hold its prefix. The router can compare the time saved on prefill with the wait for that worker. The planner faces a different question: how many fewer workers can the fleet afford when some prefill goes away?

We toggled cache-aware routing and forecasting independently on the same conversations. With both enabled, the mean eight-hour bill fell to $119.00. Mean seed spike p95 rose to 5.146 seconds. Disabling the conversion from prefill savings to extra safe worker capacity brought the result back to $133.64 and 2.762 seconds. That single switch located the planning assumption responsible for the regression. Later, after giving both policies the same margin search, the combined policy saved $13.06 per trace. Its latency advantage had a much wider interval. [Cache ablation and diagnosis](../../README.md#why-cache-aware-planning-raised-spike-latency-and-a-margin-test)

The recurring decision is whether the next dollar changes an outcome users experience. We price the whole operating window and score the requests arriving during the spike. This makes it possible to see both the hours paid for reserve and the minutes when it earns its keep. [Research retrospective](../../innovation-research-breakthroughs.md) · [How to run the replay](../how-to.md)
