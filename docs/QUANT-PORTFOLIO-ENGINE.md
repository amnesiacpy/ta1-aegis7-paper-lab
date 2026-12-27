# Quantitative portfolio research engine (v0.5.0)

This layer proposes allocations for replay and paper research. It is not an
execution authority and does not predict or guarantee profits.

## Estimation pipeline

1. `bayesian_edge` updates a Beta prior from observed trade wins/losses, computes
   a posterior win probability and a conservative lower confidence estimate.
2. Fees, slippage and funding are deducted before an edge is considered.
3. Fractional Kelly is computed from the conservative probability and empirical
   win/loss magnitudes, then hard-capped at 25% of full Kelly. The default
   multiplier is 20%; no positive conservative edge means zero allocation.
4. `covariance_matrix` estimates sample covariance and shrinks off-diagonal
   covariance toward zero to reduce estimation noise. Inputs must be synchronized
   return series; the function tail-aligns to the shortest supplied history.
5. `allocate_portfolio` maximizes a mean-variance objective using projected
   gradient steps, subject to long-only weights, per-asset Kelly caps, maximum
   asset weight, gross exposure and per-asset volatility constraints.

## Interpretation limits

- The Beta-Bernoulli model treats trade outcomes as exchangeable; regime shifts,
  serial dependence and selection bias violate that assumption.
- The payoff model uses empirical average wins/losses and is unstable with small
  samples. The prior is a regularizer, not information from the market.
- Pairwise covariance estimates can be singular or unstable. Shrinkage is a
  stabilizer, not a substitute for a robust risk model or stress scenarios.
- Mean-variance allocation is sensitive to expected-return error. Out-of-sample
  validation, block bootstrap, walk-forward splits and tail-risk constraints are
  required before considering any capital allocation.
- Outputs are fractional weights, not order quantities. Exchange lot sizes,
  minimum notional, fee tiers, funding, precision and available balance are not
  queried or validated here.

## Kraken boundary

`KrakenPublicClient` performs unauthenticated Kraken Spot ticker reads only.
The constants preserve separate Futures REST, history, charts and WebSocket
origins. `KrakenOrderGateway.submit_order` always fails closed. No private key,
signer, account endpoint, order POST, cancel, or leverage path is implemented.
Spot and Futures require independent contract tests and authorization reviews.
