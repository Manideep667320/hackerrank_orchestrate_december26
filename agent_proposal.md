# Revised Agent Development Proposal --- Are the Campaigns Working?

## 1. Problem Framing and Engineering Objective

The agent is an **evidence-based campaign decision system**, not simply
a budget-spending optimizer.

Its responsibility is to recommend:

1.  Which ads deserve funding.
2.  Where those ads should run.
3.  How much budget each eligible placement should receive.
4.  Which creative elements should be retained, edited, or tested.
5.  How much budget should remain unallocated when evidence is
    insufficient.
6.  What additional evidence would change the recommendation.

The system must optimize the client's primary business outcome while
protecting the secondary metric.

For example:

-   Primary objective: Reduce cost per fulfilled order.
-   Secondary constraint: Keep return rate at or below 8%.
-   Budget: \$10,000.

The agent must not recommend an ad simply because it generates cheap
clicks. It must follow the funnel through to fulfilled orders and
account for returns.

**Client evaluation:** Accepted. This directly addresses the business
decision rather than optimizing an easy-to-measure but potentially
irrelevant metric.

------------------------------------------------------------------------

## 2. Revised System Architecture

Retain the original pipeline structure, with stronger decision controls
and without adding unnecessary agents.

``` text
1. Request Understanding
   Identify client, campaign, objective, constraints, budget and as-of date.
                         |
                         v
2. Evidence Retrieval
   Retrieve campaign briefs, scopes, ads, delivery, outcome,
   secondary metric and A/B records.
                         |
                         v
3. Performance & Creative Analysis
   Calculate funnel performance, compare eligible segments,
   inspect relevant creatives and completed tests.
                         |
                         v
4. Budget Decision Engine
   Determine eligible placements, estimate allocation,
   enforce constraints and identify unallocated budget.
                         |
                         v
5. Validation & Evaluation
   Verify evidence, calculations, business constraints,
   recommendation quality and output schema.
                         |
                         v
6. Campaign Plan Generation
   Produce allocations, metrics, creative recommendations,
   comparisons, evidence and rationale.
```

Implement this as a modular application with deterministic components
for calculations and constraints. AI should support interpretation, not
control financial rules.

**Client evaluation:** Accepted. Six clear stages are sufficient.
Multiple independent autonomous agents communicating with each other
would add cost, debugging difficulty and failure points without proving
better decisions.

------------------------------------------------------------------------

## 3. Stage 1 --- Request Understanding

### Engineering approach

For every `case_id`, retrieve and understand:

-   `campaign_id`
-   `scope_id`
-   `as_of` date
-   Primary business objective
-   Secondary metric and its permitted threshold
-   Available campaign budget
-   Campaign deadline
-   Eligible markets, audiences and placements
-   Ad-specific spending and fulfillment restrictions

Convert the request into a structured internal representation.

Illustrative structure:

``` json
{
  "objective": {
    "primary_metric": "cost_per_fulfilled_order",
    "direction": "minimize"
  },
  "secondary_constraint": {
    "metric": "return_rate",
    "operator": "<=",
    "limit": 0.08
  },
  "budget_usd": 10000,
  "as_of": "provided_request_date",
  "eligible_scopes": [],
  "deadline": "provided_campaign_deadline"
}
```

This is an illustrative internal structure, not an assertion about the
exact source data.

### Important enhancement

Distinguish three kinds of requirements:

-   **Hard constraints:** Budget, eligible placement, ad limits and
    secondary metric threshold.
-   **Optimization objectives:** Primary performance metric.
-   **Preferences:** Creative experiments, market expansion and other
    optional recommendations.

If a required constraint cannot be identified, the agent should flag the
case rather than silently assume a value.

**Client evaluation:** Accepted. This prevents the system from solving
the wrong problem. Missing limits must not be interpreted as unlimited
spending.

------------------------------------------------------------------------

## 4. Stage 2 --- Evidence Retrieval

### Engineering approach

Build a centralized retrieval layer using the provided SQLite databases
and campaign files.

  -----------------------------------------------------------------------
  Source                              Information retrieved
  ----------------------------------- -----------------------------------
  `campaign_briefs`                   Goal, audience, qualifying outcome,
                                      budget, deadline

  `case_scopes.sqlite`                Eligible markets, audiences,
                                      placements and spend limits

  `ad_limits.sqlite`                  Ad-specific limits

  `ads.sqlite`                        Ad metadata, campaign relationship
                                      and creative details

  `delivery_report.sqlite`            Spend, impressions, engagement and
                                      delivery segments

  `outcome_reports.sqlite`            Funnel outcomes and measurement
                                      definitions

  `secondary_reports.sqlite`          Secondary metrics and underlying
                                      counts

  `ab_tests.sqlite`                   Completed comparison designs and
                                      test arms

  `video_segment_metrics.sqlite`      Video segment engagement and
                                      timestamps
  -----------------------------------------------------------------------

### Changes and enhancements

#### A. Enforce correct joins

Use the documented relationships:

-   `case_id` → case scopes.
-   `scope_id` → delivery records.
-   `campaign_id` → shared campaign brief.
-   `ad_id` → ad catalog.
-   Delivery IDs → corresponding performance reports.

Never combine records merely because their campaign or client names look
similar.

#### B. Respect the as-of date

Use only evidence available by the request's `as_of` cutoff. A report
published later must not influence the historical decision.

#### C. Preserve evidence provenance

Every retrieved record should retain:

-   Source table or file.
-   Source record ID.
-   Associated ad and scope.
-   Reporting period.
-   Publication date, where available.
-   Measurement definition.

#### D. Retrieve only relevant evidence

Do not inspect every creative or peer campaign unnecessarily. Retrieve
additional creative details when they could materially change a funding
or testing decision.

**Client evaluation:** Accepted. Incorrect joins or post-cutoff data can
produce convincing but invalid recommendations. A custom vector database
or separate retrieval agent is not necessary for the initial
implementation; the data is structured and SQLite is sufficient.

------------------------------------------------------------------------

## 5. Stage 3 --- Performance and Creative Analysis

This stage has two distinct analysis paths.

### 5.1 Performance analysis

The agent must understand the entire funnel, not just the first
interaction.

``` text
Impressions
    |
    v
Clicks
    |
    v
Starts
    |
    v
Confirmed outcomes
```

Calculate metrics using deterministic Python functions.

  -----------------------------------------------------------------------
  Metric                              Calculation
  ----------------------------------- -----------------------------------
  CTR                                 Clicks / Impressions

  Start rate                          Starts / Clicks, where definitions
                                      permit

  Outcome conversion                  Confirmed outcomes / relevant
                                      funnel denominator

  CPA                                 Spend / Confirmed outcomes

  Return rate                         Returns / applicable
                                      fulfilled-order denominator
  -----------------------------------------------------------------------

The actual denominator must follow the measurement definitions in the
supplied reports. Do not assume all reports use identical definitions.

Analyze performance by:

-   Country and region.
-   Audience and age band.
-   Language.
-   Platform and placement.
-   Date.
-   Device environment.

Use these dimensions to identify where spending is justified.

### 5.2 Evidence quality and uncertainty

A campaign with a CPA of \$10 from 10 confirmed outcomes is not
automatically better than one with a CPA of \$12 from 1,000 outcomes.

Examine:

-   Number of impressions and confirmed outcomes.
-   Reporting window.
-   Data completeness.
-   Whether outcomes are still arriving.
-   Whether the secondary metric has enough underlying observations.

Use practical evidence labels:

  -----------------------------------------------------------------------
  Label                               Meaning
  ----------------------------------- -----------------------------------
  Stronger evidence                   Relevant, sufficiently supported
                                      and reasonably comparable

  Limited evidence                    Some supporting data, but important
                                      limitations exist

  Insufficient evidence               Cannot justify a confident funding
                                      decision
  -----------------------------------------------------------------------

These are decision-support labels, not statistically calibrated
confidence scores.

Do not invent confidence intervals or claim a forecast is statistically
reliable unless the data and method support it.

### 5.3 Creative analysis

Use a multimodal model only when visual or textual creative information
matters to the decision.

Inspect:

-   Image composition, person, object and background.
-   Video opening, story, audio and product demonstration.
-   Headline, offer and CTA.
-   Whether the creative matches the intended placement and audience.

The AI should produce structured observations with references to the
original material.

Example:

-   **Observation:** Product demonstration appears late in the video.
-   **Evidence:** Original video timestamp, such as 00:08--00:14, if
    verified.
-   **Hypothesis:** A shorter version opening with the demonstration may
    improve engagement.
-   **Validation:** Test against the existing creative and evaluate
    confirmed outcomes.

Video engagement can inform which creative to test. It does not
independently establish that the creative generates more qualifying
outcomes.

### 5.4 Completed A/B comparisons

Retrieve both test arms and check:

-   What changed?
-   What remained fixed?
-   Did audience, placement and offer remain comparable?
-   How did the primary metric change?
-   How did the secondary metric change?

Only attribute a specific creative element when the test isolates that
element. Otherwise, describe the result as a comparison between complete
ads.

### 5.5 Future A/B tests

Recommend a test only when additional evidence could reasonably change
the decision.

Each proposed test should contain:

-   Control and variant.
-   What changes.
-   What stays fixed.
-   Primary success metric.
-   Secondary guardrail.
-   Result that would justify changing the plan.

When test prices are supplied, calculate both-arm costs and one-time
fees. When a result is required by a specific date, account for delivery
and reporting time.

**Client evaluation:** Accepted with conditions. The AI must not claim
that a creative element caused an improvement unless the comparison
supports that conclusion. Avoid arbitrary evidence thresholds; sample
requirements depend on the metric, baseline, variability and decision.

------------------------------------------------------------------------

## 6. Stage 4 --- Budget Decision Engine

This is the most important engineering component. It turns analysis into
a defensible spending decision.

### 6.1 Establish eligibility first

Before considering performance, eliminate placements that violate:

-   Client scope eligibility.
-   Market and audience restrictions.
-   Placement restrictions.
-   Ad-specific spending limits.
-   Fulfillment limits.
-   Campaign budget limits.

An ineligible placement must never be rescued by strong historical
performance.

### 6.2 Classify ads into three decision groups

  -----------------------------------------------------------------------
  Decision                            Meaning
  ----------------------------------- -----------------------------------
  **Fund now**                        Relevant outcome evidence supports
                                      funding and the placement satisfies
                                      client constraints.

  **Test first**                      Promising, but not sufficiently
                                      validated; a controlled experiment
                                      could change the decision.

  **Do not fund**                     Violates constraints, has
                                      unsuitable evidence, or fails the
                                      business objective.
  -----------------------------------------------------------------------

These classifications must be supported by explicit reasons.

### 6.3 Allocation strategy

Do not start with a complex mathematical optimizer. Implement a
constrained, evidence-based allocation process:

1.  Calculate available budget.
2.  Remove ineligible placements.
3.  Assess primary metric performance.
4.  Check secondary metric compliance and evidence quality.
5.  Identify placements with defensible funding cases.
6.  Respect ad and scope spending limits.
7.  Allocate budget conservatively using observed performance and
    available evidence.
8.  Leave unsupported budget unallocated.

Do not assume that doubling spend doubles confirmed outcomes.

Historical CPA is not necessarily marginal CPA. If additional budget is
likely to reach a different audience or exhaust a high-performing
segment, historical results may not scale.

### 6.4 Protecting the secondary metric

Checking whether the historical return rate is below 8% is not
sufficient by itself.

Suppose:

-   Historical return rate: 7%.
-   Client limit: 8%.
-   Underlying observations: Limited.

The system should not automatically classify the placement as safe. The
observed metric is below the limit, but the evidence may not be
sufficient to support additional spending.

Use three practical outcomes:

  Secondary metric assessment   Decision
  ----------------------------- ---------------------------------------
  Supported within limit        Eligible for funding consideration
  Near limit or uncertain       Conservative allocation or test-first
  Above limit                   Reject or flag for corrective action

If the available data cannot establish reasonable compliance, say so. Do
not claim a guarantee about future returns.

### 6.5 Allocation and unallocated budget

Illustrative \$10,000 campaign plan:

  Item                  Amount
  ------------- --------------
  Placement A          \$4,000
  Placement B          \$3,000
  Unallocated          \$3,000
  **Total**       **\$10,000**

The remaining \$3,000 is not automatically assigned to a proposed A/B
test. It remains unallocated in the rollout plan until the client
approves and funds a separate experiment.

The challenge defines `unallocated_budget_usd` based on rollout
allocations alone. Proposed test costs belong in the comparison
recommendation, not in the rollout allocation calculation.

**Client evaluation:** Accepted. A \$7,000 defensible allocation is
preferable to a \$10,000 allocation built on weak assumptions. Do not
use an optimizer that produces precise-looking allocations without
evidence about marginal performance.

------------------------------------------------------------------------

## 7. Stage 5 --- Validation and Evaluation

This stage has two perspectives: engineering correctness and client
decision quality.

### 7.1 Engineering validation

Use deterministic Python validation to check:

-   All 500 scored requests have one output row.
-   No duplicate or missing `case_id`.
-   All JSON fields parse correctly.
-   Allocation values are non-negative.
-   Allocation totals do not exceed the available budget.
-   Allocations respect scope and ad-specific limits.
-   Only eligible placements are funded.
-   Unallocated budget reconciles with rollout allocations.
-   Evidence references exist.
-   Evidence respects the `as_of` cutoff.
-   Creative claims are linked to actual creative evidence.
-   Completed and proposed A/B tests are not confused.
-   Test cost and timing are included when required.
-   Primary and secondary metrics are correctly represented.

### 7.2 Client-level evaluation

For every scored case, assess:

  -----------------------------------------------------------------------
  Evaluation area                     Client question
  ----------------------------------- -----------------------------------
  Evidence                            Did you retrieve the correct
                                      records and use relevant evidence?

  Reasoning                           Do your comparisons and creative
                                      claims actually follow from the
                                      data?

  Decision                            Does the recommendation meet my
                                      objective and respect my
                                      constraints?

  Decision usefulness                 Does the rationale explain what to
                                      do, why, what risks remain and what
                                      would change the decision?
  -----------------------------------------------------------------------

### 7.3 Baseline comparison

Compare the agent against simple baselines:

-   Equal allocation across eligible placements.
-   Allocation based on historical CPA, subject to basic constraints.
-   A conservative rule-based allocation.

Evaluate whether the agent produces better business decisions, not
simply more detailed explanations.

Where historical outcomes are available, evaluate forecasts against
subsequently observed results without leaking those later results into
the original recommendation.

### 7.4 Evaluation verdicts

For each case, record:

-   Pass.
-   Partial pass.
-   Fail.

Include a concise reason and relevant evidence.

Identify critical failures separately, particularly:

-   Secondary constraint violations.
-   Unsupported funding.
-   Invalid eligibility.
-   Incorrect evidence cutoff.
-   Budget overspending.

A high average score must not conceal a serious client-protection
failure.

**Client evaluation:** Accepted. Hard constraints must be checked with
code; subjective reasoning can be assessed with a grounded evaluator. An
AI judge must not be the sole evaluator.

------------------------------------------------------------------------

## 8. AI Contribution Versus Deterministic Engineering

Preserve the boundary between AI-assisted interpretation and
deterministic calculations.

  -----------------------------------------------------------------------
  Component               Recommended approach    Reason
  ----------------------- ----------------------- -----------------------
  Request interpretation  LLM, where needed       Understand varied
                                                  client instructions

  Data retrieval          Python + SQLite         Accurate, traceable
                                                  joins

  Metric calculations     Python                  Reproducible arithmetic

  Creative inspection     Multimodal model        Interpret
                                                  image/video/text
                                                  content

  A/B analysis            Python + grounded LLM   Calculate changes and
                          explanation             explain implications

  Budget allocation       Python decision engine  Enforce constraints and
                                                  budget

  Forecasting             Statistical methods     Avoid unsupported
                          where supported         predictions

  Final rationale         LLM using verified      Produce readable client
                          evidence                explanations

  Validation              Python rules +          Detect invalid
                          evaluator               decisions and weak
                                                  reasoning
  -----------------------------------------------------------------------

### Explicitly avoid

-   Multiple agents doing the same analysis.
-   An LLM calculating metrics without deterministic verification.
-   Letting an LLM directly decide whether a hard constraint is
    satisfied.
-   Creating a custom vector database when SQLite queries are
    sufficient.
-   Building a forecasting model before establishing reliable historical
    baselines.
-   Generating elaborate creative recommendations for every ad
    regardless of relevance.

**Client evaluation:** Accepted. Use AI where it provides a capability
that deterministic code cannot reasonably provide, not merely to make
the product appear agentic.

------------------------------------------------------------------------

## 9. Forecasting Strategy

Forecasting should be included, but it must not become an excuse for
false precision.

### Phase 1: Historical baseline

Calculate observed performance using supplied reports:

-   Spend.
-   Confirmed outcomes.
-   CPA.
-   Secondary metric.
-   Relevant delivery segment.
-   Reporting window.

### Phase 2: Conservative estimates

Where the data supports an estimate, provide:

-   Expected performance.
-   Evidence period.
-   Sample size.
-   Key assumptions.
-   Limitations.

Use historical ranges or conservative scenarios where appropriate.

### Phase 3: Explicit uncertainty

Distinguish three categories:

  Category    Example
  ----------- ----------------------------------------------------------
  Observed    Historical CPA was \$12
  Estimated   Expected CPA may be around the observed historical range
  Unknown     Marginal CPA after increasing spend is not established

Do not manufacture a forecast merely because a request asks for one.

### Phase 4: Validate forecasts

Compare predictions with subsequent actual outcomes where suitable data
exists. Track whether forecast errors are systematically optimistic or
pessimistic.

**Client evaluation:** Accepted with conditions. An honest statement
that future CPA is unknown is preferable to a fabricated estimate such
as \$11.43.

------------------------------------------------------------------------

## 10. Known Weaknesses and Risk Management

  -----------------------------------------------------------------------
  Risk                    Why it matters          Practical response
  ----------------------- ----------------------- -----------------------
  Attribution bias        An ad may receive       Use supplied
                          credit for outcomes it  attribution definitions
                          did not cause           and A/B evidence

  Small samples           Performance may be      Label evidence
                          unstable                limitations

  Delayed reporting       Recent outcomes may be  Respect publication
                          incomplete              dates and reporting
                                                  windows

  Budget scaling          Historical CPA may not  Avoid assuming linear
                          survive higher spend    performance

  Confounded comparisons  Multiple creative       Compare whole ads
                          elements may change     rather than claiming
                          together                one element caused the
                                                  result

  Secondary metric        Historical compliance   Make conservative
  uncertainty             does not guarantee      funding decisions
                          future compliance       

  Data inconsistency      Incorrect joins can     Validate relationships
                          corrupt conclusions     and source IDs

  AI hallucination        Creative claims may not Require source-grounded
                          match actual assets     references

  Over-optimization       The system may spend    Permit unallocated
                          budget just to use it   budget
  -----------------------------------------------------------------------

**Client evaluation:** Accepted. These are real risks and should be
visible to the client rather than hidden behind a confidence score.

------------------------------------------------------------------------

## 11. Revised Implementation Roadmap

Implement this in six practical phases, with a working output at the end
of each phase.

### Phase 1 --- Data foundation

-   Inspect the dataset and SQLite schemas.
-   Map joins and relationships.
-   Build structured request and campaign representations.
-   Validate data completeness and as-of filtering.

**Deliverable:** Reliable evidence retrieval.

### Phase 2 --- Performance analysis

-   Implement funnel calculations.
-   Analyze eligible delivery segments.
-   Calculate primary and secondary metrics.
-   Identify incomplete or weak evidence.

**Deliverable:** Evidence-backed performance report.

### Phase 3 --- Creative intelligence

-   Inspect relevant image, video and text assets.
-   Retrieve completed A/B tests.
-   Identify test opportunities.
-   Generate evidence-linked creative recommendations.

**Deliverable:** Creative and comparison analysis.

### Phase 4 --- Decision engine

-   Enforce eligibility and spending constraints.
-   Classify ads into fund, test and do-not-fund.
-   Allocate budget conservatively.
-   Calculate unallocated budget.
-   Produce uncertainty and risk explanations.

**Deliverable:** Defensible campaign plan.

### Phase 5 --- Evaluation

-   Build deterministic validation.
-   Evaluate evidence, reasoning and decisions.
-   Compare against baseline strategies.
-   Inspect failure cases and revise rules.

**Deliverable:** Evaluation report for all 500 cases.

### Phase 6 --- Submission hardening

-   Run the complete 500-request dataset.
-   Generate the required `output.csv`.
-   Generate `evaluation/evaluation.md`.
-   Generate `evaluation/usage_report.md`.
-   Validate packaging, row counts and output consistency.

**Deliverable:** Reproducible submission package.

The roadmap follows the challenge's actual output and evaluation
requirements. It does not assume that a production dashboard, deployment
platform, live campaign integration or autonomous advertising execution
is required.

------------------------------------------------------------------------

## 12. Final Client Acceptance Review

  -----------------------------------------------------------------------
  Requirement             Revised approach        Client decision
  ----------------------- ----------------------- -----------------------
  Understand client       Explicit primary and    Accept
  objectives              secondary metrics       

  Retrieve campaign       Structured, traceable   Accept
  evidence                data retrieval          

  Analyze performance     Full-funnel, segmented  Accept
                          metrics                 

  Understand creatives    Targeted multimodal     Accept with evidence
                          inspection              

  Compare campaigns       Controlled comparisons  Accept
                          and honest attribution  

  Forecast performance    Conservative,           Conditional
                          uncertainty-aware       

  Allocate budget         Evidence-based          Accept for prototype
                          constrained allocation  

  Protect client limits   Hard validation plus    Mandatory
                          uncertainty handling    

  Leave budget            Explicitly permitted    Accept
  unallocated                                     

  Evaluate                Deterministic checks    Mandatory
  recommendations         and client-oriented     
                          evaluation              
  -----------------------------------------------------------------------

### What the client would approve

**Prototype approval:** Approved.

Development and offline evaluation against the provided 500 marketing
requests are acceptable.

**Autonomous budget execution:** Not approved.

The system has not demonstrated that its allocations outperform existing
decision-making or remain reliable under increased spending.

**Client-facing recommendations:** Conditional.

Recommendations can be presented after validation, with evidence,
limitations and approval by a human marketer.

------------------------------------------------------------------------

## Final Engineering Recommendation

Build a **constrained marketing decision agent**, not a collection of
autonomous AI agents.

The core should be:

-   Python for data processing, calculations, allocation and validation.
-   SQLite for structured evidence retrieval.
-   A multimodal model for relevant creative inspection.
-   An LLM for interpreting requests and generating evidence-grounded
    explanations.
-   A separate evaluation layer to test decisions against client
    objectives.

The biggest engineering challenge is not generating recommendations. It
is ensuring that every recommendation is supported by the correct
evidence, respects the client's business constraints, and does not
pretend to know how performance will change when more money is spent.

**Implementation priority:** Do not start with the AI components. First
build the data joins, funnel calculations and constraint validator. If
those foundations are wrong, adding more AI will only make incorrect
recommendations sound more convincing.
