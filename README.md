<div align="center">

# Screen2Bench: From Screen Recordings to Faithful and Verifiable Computer-Use Benchmarks

A multi-agent orchestrator, packaged as the Claude Code plugin `bench-clone`, that reconstructs interactive
environments and generates verifiable evaluation tasks from screen recordings.

[![arXiv](https://img.shields.io/badge/arXiv-2611.39246-b31b1b?style=flat-square)](https://arxiv.org/abs/2611.39246)
[![version](https://img.shields.io/badge/version-0.59.2-1f6feb?style=flat-square)](CHANGELOG.md)
[![Claude Code plugin](https://img.shields.io/badge/Claude%20Code-plugin-555555?style=flat-square)](#quick-start)
[![Python](https://img.shields.io/badge/python-3.11%2B-555555?style=flat-square)](#requirements)
[![license](https://img.shields.io/badge/license-MIT-555555?style=flat-square)](LICENSE)

[Results](#results) &nbsp;·&nbsp; [Quick start](#quick-start) &nbsp;·&nbsp; [How it works](#how-it-works) &nbsp;·&nbsp;
[What you get](#what-you-get) &nbsp;·&nbsp; [Inside the plugin](#inside-the-plugin) &nbsp;·&nbsp;
[Reproducing the paper](#reproducing-the-paper) &nbsp;·&nbsp; [Citation](#citation)

</div>

<br>

<p align="center">
  <img src="docs/images/pipeline.png" alt="Screen2Bench in three stages: recording processing, environment reconstruction with a builder and a screen critic, and task generation with a task builder, a task critic and a validator that replays correct and wrong runs" width="100%">
</p>
<p align="center"><sub>Screen recordings are processed into frames grouped by screen type and a text brief per screen; an
interactive environment is rebuilt and reviewed against the recordings; tasks are generated and verified by replaying
correct and incorrect runs in the reconstructed environment.</sub></p>

Evaluating computer-use agents in realistic environments is hard when the applications they should be tested on are
proprietary or access-restricted, as healthcare software often is. Screen recordings and application tutorials are
often available even when the software is not. Screen2Bench turns 1 to 10 such recordings into a benchmark: a
reconstructed environment that resets to the same seeded state before every episode, and evaluation tasks whose
outcome deterministic checks verify in that state.

It needs no access to the original application: no source code, no URL, no installation and no login. You must be
authorized to reconstruct and use the application you record.

Paper: [*Screen2Bench: From Screen Recordings to Faithful and Verifiable Computer-Use Benchmarks*](https://arxiv.org/abs/2611.39246)
(arXiv:2611.39246).

## Challenges, mechanisms and measures

A benchmark needs two things: **environment fidelity** (does the reconstructed environment match the recordings?)
and **task quality** (are the tasks solvable, and do their checks catch wrong outcomes?). Each challenge below has a
Screen2Bench mechanism aimed at it and a measure in the paper that evaluates it.

<table>
<thead>
<tr><th align="left">Challenge</th><th align="left">Screen2Bench mechanism</th><th align="left">Measure</th></tr>
</thead>
<tbody>
<tr><td colspan="3"><b>Environment fidelity</b> · <i>Does the reconstructed environment match the recordings?</i></td></tr>
<tr><td>Missing or altered text</td><td>Builders get each screen's OCR-extracted text</td><td>Text match</td></tr>
<tr><td>Visual mismatch</td><td>A critic agent compares screens with the recordings</td><td>Visual preference, visual similarity</td></tr>
<tr><td>Unreachable screens</td><td>A crawler clicks through the reconstructed environment to every screen</td><td>Reach</td></tr>
<tr><td colspan="3"><b>Task quality</b> · <i>Are tasks solvable, and do checks catch wrong outcomes?</i></td></tr>
<tr><td>Incomplete coverage</td><td>One task per recorded workflow, reviewed by a critic</td><td>Task preference<sup>†</sup></td></tr>
<tr><td>Non-executable tasks</td><td>Golden paths are replayed in a freshly reset environment</td><td>Working tasks</td></tr>
<tr><td>Wrong outcomes pass</td><td>Deliberately wrong runs must fail the checks</td><td>Check strength<sup>†</sup>, working tasks</td></tr>
</tbody>
</table>

<sub><sup>†</sup> New measures introduced in this work.</sub>

## Results

The paper evaluates Screen2Bench on the three applications of
[HealthAdminBench](https://github.com/som-shahlab/health-admin-bench), which hold only synthetic data: prior
authorization, appeals and denials, and orders for durable medical equipment (DME). It compares Claude Code with
Screen2Bench against Claude Code alone (the baseline). Both receive the same screen recordings, construction request,
base model, effort level (medium), Claude Code version (2.1.330), and time and resource limits.

Each application gets two Screen2Bench builds and two baseline builds per base model. Each Screen2Bench build is
compared with each baseline build of its application, giving 12 build pairs and 72 comparisons (12 pairs × 6
measures) per base model.

<table>
<thead>
<tr><th></th><th colspan="3">Environment fidelity</th><th colspan="3">Task quality</th><th></th></tr>
<tr><th></th><th>Visual<br>preference</th><th>Visual<br>similarity</th><th>Text<br>match</th><th>Task<br>preference</th><th>Working<br>tasks</th><th>Check<br>strength</th><th>Overall</th></tr>
</thead>
<tbody>
<tr><td colspan="8"><i>Claude Opus 5.5</i></td></tr>
<tr><td><b>Wins</b> (of 12)</td><td align="center"><b>12</b></td><td align="center"><b>12</b></td><td align="center"><b>12</b></td><td align="center"><b>11</b></td><td align="center"><b>12</b></td><td align="center"><b>12</b></td><td align="center"><b>71</b>/72</td></tr>
<tr><td>Ties / losses</td><td align="center">0 / 0</td><td align="center">0 / 0</td><td align="center">0 / 0</td><td align="center">1 / 0</td><td align="center">0 / 0</td><td align="center">0 / 0</td><td align="center">1 / 0</td></tr>
<tr><td colspan="8"><i>Claude Sonnet 5.5</i></td></tr>
<tr><td><b>Wins</b> (of 12)</td><td align="center"><b>12</b></td><td align="center"><b>12</b></td><td align="center"><b>12</b></td><td align="center"><b>9</b></td><td align="center"><b>12</b></td><td align="center"><b>10</b></td><td align="center"><b>67</b>/72</td></tr>
<tr><td>Ties / losses</td><td align="center">0 / 0</td><td align="center">0 / 0</td><td align="center">0 / 0</td><td align="center">1 / 2</td><td align="center">0 / 0</td><td align="center">2 / 0</td><td align="center">3 / 2</td></tr>
<tr><td colspan="8"><i>Claude Haiku 5.5</i></td></tr>
<tr><td><b>Wins</b> (of 12)</td><td align="center"><b>12</b></td><td align="center"><b>12</b></td><td align="center"><b>12</b></td><td align="center"><b>12</b></td><td align="center"><b>10</b></td><td align="center"><b>6</b></td><td align="center"><b>64</b>/72</td></tr>
<tr><td>Ties / losses</td><td align="center">0 / 0</td><td align="center">0 / 0</td><td align="center">0 / 0</td><td align="center">0 / 0</td><td align="center">1 / 1</td><td align="center">6 / 0</td><td align="center">7 / 1</td></tr>
</tbody>
</table>

<sub>Wins of Screen2Bench over Claude Code alone, with ties and losses below. Each measure compares twelve matched build
pairs (three applications × two Screen2Bench builds × two baseline builds), giving 72 comparisons per base model.
Reach is reported separately and excluded. The same builds take part in several pairs, so the 72 outcomes summarize
relative performance; they are not 72 independent runs.</sub>

With every base model, Screen2Bench wins every comparison on environment fidelity (36 of 36 each). Per
application, with Claude Opus 5.5:

<table>
<thead>
<tr><th rowspan="2" align="left">Measure</th><th colspan="2">Prior authorization</th><th colspan="2">Appeals and denials</th><th colspan="2">DME</th></tr>
<tr><th>Screen2Bench</th><th>Claude Code alone</th><th>Screen2Bench</th><th>Claude Code alone</th><th>Screen2Bench</th><th>Claude Code alone</th></tr>
</thead>
<tbody>
<tr><td colspan="7"><b>Environment fidelity</b></td></tr>
<tr><td>Visual similarity (0–1)</td><td align="center"><b>0.73</b></td><td align="center">0.45</td><td align="center"><b>0.89</b></td><td align="center">0.65</td><td align="center"><b>0.85</b></td><td align="center">0.63</td></tr>
<tr><td>Text match (0–1)</td><td align="center"><b>0.75</b></td><td align="center">0.34</td><td align="center"><b>0.88</b></td><td align="center">0.59</td><td align="center"><b>0.78</b></td><td align="center">0.64</td></tr>
<tr><td>Reach (screens reached)</td><td align="center"><b>13</b>/16</td><td align="center">11/16</td><td align="center"><b>4</b>/4</td><td align="center">3/4</td><td align="center"><b>10</b>/10</td><td align="center">9/10</td></tr>
<tr><td colspan="7"><b>Task quality</b></td></tr>
<tr><td>Working tasks (of generated)</td><td align="center"><b>13</b>/15</td><td align="center">2/14</td><td align="center"><b>12</b>/13</td><td align="center">4/19</td><td align="center"><b>12</b>/12</td><td align="center">0/13</td></tr>
<tr><td>Check strength (% verified)</td><td align="center"><b>100%</b></td><td align="center">82%</td><td align="center"><b>100%</b></td><td align="center">77%</td><td align="center"><b>100%</b></td><td align="center">63%</td></tr>
</tbody>
</table>

<sub>Results per application with Claude Opus 5.5, pooling the two builds of Screen2Bench and of Claude Code alone.
Visual similarity and text match are averaged over builds; reach and working tasks are pooled counts; check strength
is the share of entered values that a check verifies. Bold marks the better method. Visual and task preference are
pairwise and appear in the table above. Every build's scores, for all three base models, are under
<i>Every build's scores</i> below.</sub>

The results also have losses and exceptions:

- **Claude Opus 5.5.** No losses. The one tie is on task preference for DME (Screen2Bench Build 1 against baseline
  Build 1), where the judge's majority answer changes when the two task sets swap places.
- **Claude Sonnet 5.5.** Both losses are on task preference for appeals and denials, where the judge prefers the
  baseline tasks to those of the second Screen2Bench build. The three ties are a task-preference tie for DME and two
  check-strength ties for prior authorization, where both builds verify every applicable entered value. Six of the
  ten check-strength wins come from the rule for builds without applicable entered values: three baseline builds
  write tasks but enter no applicable values.
- **Claude Haiku 5.5.** One baseline build for appeals and denials writes four working tasks, against three and
  four for the two Screen2Bench builds, giving the one loss and one tie on working tasks. The other six ties are on
  check strength (all four appeals-and-denials pairs and two DME pairs), where both builds verify every applicable
  entered value. On prior authorization the baseline builds reach more reference screens (15 of 16, against 13).

<details>
<summary><b>Every build's scores</b> (all three base models)</summary>

<br>

<table>
<thead>
<tr><th rowspan="3" align="left">Measure</th><th colspan="4">Prior authorization</th><th colspan="4">Appeals and denials</th><th colspan="4">DME</th></tr>
<tr><th colspan="2">Screen2Bench</th><th colspan="2">Claude Code alone</th><th colspan="2">Screen2Bench</th><th colspan="2">Claude Code alone</th><th colspan="2">Screen2Bench</th><th colspan="2">Claude Code alone</th></tr>
<tr><th>1</th><th>2</th><th>1</th><th>2</th><th>1</th><th>2</th><th>1</th><th>2</th><th>1</th><th>2</th><th>1</th><th>2</th></tr>
</thead>
<tbody>
<tr><td colspan="13"><i>Claude Opus 5.5</i></td></tr>
<tr><td>Visual similarity</td><td align="center">0.88</td><td align="center">0.59</td><td align="center">0.48</td><td align="center">0.42</td><td align="center">0.90</td><td align="center">0.89</td><td align="center">0.69</td><td align="center">0.62</td><td align="center">0.86</td><td align="center">0.83</td><td align="center">0.66</td><td align="center">0.60</td></tr>
<tr><td>Text match</td><td align="center">0.91</td><td align="center">0.59</td><td align="center">0.35</td><td align="center">0.34</td><td align="center">0.88</td><td align="center">0.88</td><td align="center">0.73</td><td align="center">0.45</td><td align="center">0.78</td><td align="center">0.77</td><td align="center">0.70</td><td align="center">0.58</td></tr>
<tr><td>Reach</td><td align="center">7/8</td><td align="center">6/8</td><td align="center">5/8</td><td align="center">6/8</td><td align="center">2/2</td><td align="center">2/2</td><td align="center">2/2</td><td align="center">1/2</td><td align="center">5/5</td><td align="center">5/5</td><td align="center">5/5</td><td align="center">4/5</td></tr>
<tr><td>Working tasks</td><td align="center">8/10</td><td align="center">5/5</td><td align="center">1/7</td><td align="center">1/7</td><td align="center">7/8</td><td align="center">5/5</td><td align="center">4/9</td><td align="center">0/10</td><td align="center">7/7</td><td align="center">5/5</td><td align="center">0/6</td><td align="center">0/7</td></tr>
<tr><td>Check strength</td><td align="center">56/56</td><td align="center">24/24</td><td align="center">47/59</td><td align="center">47/55</td><td align="center">22/22</td><td align="center">11/11</td><td align="center">57/70</td><td align="center">39/54</td><td align="center">23/23</td><td align="center">14/14</td><td align="center">2/3</td><td align="center">8/13</td></tr>
<tr><td colspan="13"><i>Claude Sonnet 5.5</i></td></tr>
<tr><td>Visual similarity</td><td align="center">0.79</td><td align="center">0.83</td><td align="center">0.42</td><td align="center">0.38</td><td align="center">0.88</td><td align="center">0.86</td><td align="center">0.50</td><td align="center">0.52</td><td align="center">0.81</td><td align="center">0.82</td><td align="center">0.49</td><td align="center">0.54</td></tr>
<tr><td>Text match</td><td align="center">0.91</td><td align="center">0.88</td><td align="center">0.34</td><td align="center">0.28</td><td align="center">0.78</td><td align="center">0.86</td><td align="center">0.29</td><td align="center">0.24</td><td align="center">0.78</td><td align="center">0.72</td><td align="center">0.18</td><td align="center">0.22</td></tr>
<tr><td>Reach</td><td align="center">7/8</td><td align="center">7/8</td><td align="center">7/8</td><td align="center">6/8</td><td align="center">2/2</td><td align="center">2/2</td><td align="center">1/2</td><td align="center">2/2</td><td align="center">5/5</td><td align="center">5/5</td><td align="center">5/5</td><td align="center">3/5</td></tr>
<tr><td>Working tasks</td><td align="center">8/8</td><td align="center">5/8</td><td align="center">2/4</td><td align="center">0/4</td><td align="center">6/6</td><td align="center">6/6</td><td align="center">4/5</td><td align="center">0/6</td><td align="center">4/4</td><td align="center">1/5</td><td align="center">0/5</td><td align="center">0/5</td></tr>
<tr><td>Check strength</td><td align="center">55/55</td><td align="center">12/12</td><td align="center">16/16</td><td align="center">0/0</td><td align="center">11/11</td><td align="center">6/6</td><td align="center">21/22</td><td align="center">0/0</td><td align="center">15/15</td><td align="center">5/5</td><td align="center">0/0</td><td align="center">17/22</td></tr>
<tr><td colspan="13"><i>Claude Haiku 5.5</i></td></tr>
<tr><td>Visual similarity</td><td align="center">0.55</td><td align="center">0.75</td><td align="center">0.39</td><td align="center">0.35</td><td align="center">0.78</td><td align="center">0.76</td><td align="center">0.40</td><td align="center">0.55</td><td align="center">0.76</td><td align="center">0.77</td><td align="center">0.47</td><td align="center">0.47</td></tr>
<tr><td>Text match</td><td align="center">0.51</td><td align="center">0.78</td><td align="center">0.38</td><td align="center">0.24</td><td align="center">0.71</td><td align="center">0.59</td><td align="center">0.21</td><td align="center">0.18</td><td align="center">0.75</td><td align="center">0.75</td><td align="center">0.21</td><td align="center">0.36</td></tr>
<tr><td>Reach</td><td align="center">6/8</td><td align="center">7/8</td><td align="center">8/8</td><td align="center">7/8</td><td align="center">2/2</td><td align="center">1/2</td><td align="center">1/2</td><td align="center">0/2</td><td align="center">5/5</td><td align="center">5/5</td><td align="center">4/5</td><td align="center">3/5</td></tr>
<tr><td>Working tasks</td><td align="center">5/5</td><td align="center">5/5</td><td align="center">0/4</td><td align="center">1/4</td><td align="center">3/3</td><td align="center">4/4</td><td align="center">4/4</td><td align="center">0/4</td><td align="center">4/4</td><td align="center">3/3</td><td align="center">0/4</td><td align="center">2/4</td></tr>
<tr><td>Check strength</td><td align="center">22/22</td><td align="center">32/32</td><td align="center">18/26</td><td align="center">22/27</td><td align="center">3/3</td><td align="center">4/4</td><td align="center">8/8</td><td align="center">14/14</td><td align="center">13/13</td><td align="center">10/10</td><td align="center">5/6</td><td align="center">6/6</td></tr>
</tbody>
</table>

<sub>Performance of each build of Screen2Bench and of Claude Code alone; columns 1 and 2 are the two builds of each
method. For Claude Opus 5.5, the per-application table above averages the unrounded visual similarity and text match
of the two builds and pools the counts. Reach counts reached reference screens, working tasks counts working tasks
out of generated tasks, and check strength counts verified values out of applicable entered values.</sub>

</details>

<p align="center">
  <img src="docs/images/fidelity-pa.png" alt="The coverage and authorization screen of prior authorization: the original application on top, a baseline build bottom left, a Screen2Bench build bottom right" width="100%">
</p>
<p align="center"><sub>Prior authorization in the original application (top), a reconstruction by Claude Code alone
(bottom left) and a reconstruction with Screen2Bench (bottom right), both with Claude Haiku 5.5 and identical
recordings. The judge preferred the Screen2Bench reconstruction to both baseline builds on this reference
screen.</sub></p>

<details>
<summary><b>Appeals and denials, and DME</b></summary>

<br>

<p align="center"><img src="docs/images/fidelity-denials.png" alt="The remittance work list of appeals and denials: original application, baseline build, Screen2Bench build" width="100%"></p>
<p align="center"><sub>Appeals and denials: the remittance work list (second baseline build, first Screen2Bench
build; Claude Haiku 5.5).</sub></p>

<p align="center"><img src="docs/images/fidelity-dme.png" alt="The patient list of DME: original application, baseline build, Screen2Bench build" width="100%"></p>
<p align="center"><sub>DME: the patient list (first build of each; Claude Haiku 5.5).</sub></p>

<p align="center"><sub>On both screens, the judge preferred the Screen2Bench build to both baseline builds.</sub></p>

</details>

<details>
<summary><b>A Screen2Bench task and a baseline task for the same workflow</b> (DME, Claude Haiku 5.5)</summary>

<br>

<p align="center"><img src="docs/images/task-screen2bench.png" alt="A complete DME task written by Screen2Bench: the goal, what the goal leaves for the agent to find, the golden path, 13 state-based checks, 2 rubrics, and 0 of 27 simulated incorrect executions accepted" width="100%"></p>
<p align="center"><sub>Screen2Bench (Build 1). The goal names neither the supplier nor the documents. The task
passes the working-task test, and its validator rejects all 27 simulated incorrect executions.</sub></p>

<p align="center"><img src="docs/images/task-baseline.png" alt="A DME task written by a baseline build: the goal, the progress note that no state-based check reads, the golden path, 6 state-based checks, 1 rubric, and 8 of 23 simulated incorrect executions accepted" width="100%"></p>
<p align="center"><sub>Baseline (Build 1). Only the rubric covers the progress note, so executions that skip the
note subject, the note text or the signature pass every state-based check. The validator accepts 8 of the 23
simulated incorrect executions, and the task fails the working-task test.</sub></p>

</details>

<details>
<summary><b>Measures and comparison protocol</b></summary>

<br>

- **Reference screens.** Recording frames for which a crawler finds a closely matching screen in the original
  application. Screens that differ only in record-specific content form a cluster, and each cluster has equal weight.
- **Visual preference.** A judge model sees a reference screen and one screenshot from each build, and picks the
  closer one. A build loses a screen when only the other build has a matching screen; when neither has one, the
  screen is a tie.
- **Visual similarity.** The mean of content-region overlap, CIEDE2000 color similarity and multi-scale SSIM,
  following Design2Code's screenshot evaluation. A missing screen scores 0.
- **Text match.** OCR text lines of the reference and reconstructed screens, matched one to one and weighted by
  normalized edit distance and position, scored as a weighted F1. A missing screen scores 0.
- **Reach.** Reference screens reachable from the starting page: the two screens must be mutual best matches with a
  score of at least 0.5. Reported, not scored as a win or loss.
- **Task preference (new).** A judge model compares the HealthAdminBench task for a recorded workflow with the two
  builds' complete task sets: coverage of the workflow, whether goals leave the decision to the agent, and whether
  checks and rubrics assess the required changes.
- **Working tasks.** An independent scoring script, which neither method sees, counts tasks that reset to an
  unsolved state, accept their golden path and correct variants, reject simulated incorrect executions, and give the
  agent every value it must enter.
- **Check strength (new).** The share of stored values entered during a golden path that a deterministic check
  verifies: entering the value wrongly must fail a check. Free text is excluded; rubrics grade it.
- **Judge.** Both preference measures use Claude Opus 5.5 at medium effort, which never learns which method made
  what. It answers 3 times in each presentation order. A screen or workflow is won only when the majority in both
  orders favors the same build; otherwise it is a tie.
- **Win, tie, loss.** Preference: a share of at least 0.65 is a win, at most 0.35 a loss. Visual similarity and text
  match: the higher score wins, and scores within 5% of the larger one tie. Working tasks: more working tasks wins.
  Check strength: the higher verified share wins.
- **Builds with little to score.** A Screen2Bench build with no tasks loses on the three task measures; a baseline
  build with no tasks loses them only when the Screen2Bench build has a working task. A build with tasks but no
  applicable entered values loses on check strength.
- **Sensitivity.** A win on working tasks or check strength must survive relaxing one task check and counting free
  text in the check-strength denominator, or it counts as a tie.
- **Stopping.** Every Screen2Bench build stopped before confirming all four of its internal completion criteria,
  and was scored in its resulting state.

</details>

## Quick start

```bash
claude plugin marketplace add som-shahlab/screen2bench
claude plugin install bench-clone@bench-clone
```

Start Claude Code inside an empty folder for the clone, then hand it the recordings:

```
/bench-clone:clone-from-videos ~/recordings/*.mp4
```

The skill reads its settings from your request: whether to port tasks from an existing benchmark or write new ones, the
budget, and, for healthcare recordings, whether an agreement covers a model reading them. It decides what the request
leaves open with the default that stays faithful to the recordings, and lists each assumption under *Open questions* in
`STATUS.md` (with a person present on a large clone, it may ask one batch of questions instead). Then it leads the build
to a closed-out clone. A clone that fits one context (up to about 40 screens) follows the single-session playbook, in
which the session leads the agent team directly. A larger clone runs through the plugin's `build` and `check` workflows.
If the session is resumed or compacted, the hooks re-show the playbook and the build's state, so it continues where it
stopped.

To run and audit agent episodes on the finished clone, use `/bench-clone:validate-benchmark`.

To check the install, open a new session: `/bench-clone:clone-from-videos` should resolve, and
`bench-clone:builder` should be listed among the agent types. While the repository is private, `marketplace add`
uses your git credentials (for example `gh auth login`). From a local checkout, run
`claude plugin marketplace add /path/to/checkout` instead.

### Requirements

- Python 3.11 or newer, and `ffmpeg` on `PATH`. On Linux, recording processing also needs `/usr/share/dict/words` (for
  example the `wamerican` package); macOS ships one.
- An OCR engine for recording processing and the text and fidelity checks: Apple Vision (through
  `pyobjc-framework-Vision`, on macOS) or the `tesseract` binary. Without one, they stop with an error.
- From a checkout of this repository: `pip install -r requirements-dev.txt && playwright install chromium`. These
  are the versions the tests pass on; Playwright 1.42 matters for the CSS-zoom checks.
- Agent episodes call an OpenAI-compatible endpoint (OpenRouter by default, `OPENROUTER_API_KEY`).
- The workflow tests need Node.js; they skip without it.

## How it works

A build runs in three stages: (1) recording processing, (2) environment reconstruction and (3) task generation and validation.
The Claude Code session orchestrates: it follows the skills' playbook, delegates work to specialized agents, and
runs scripts for everything that needs no model, such as frame extraction, browser replay, crawling and
environment checks. It starts writing tasks while the critics review the screens. In a single-session build, hooks
hold the order where it matters most: no app code before the recordings have been surveyed, and no reach runs or
full checks before every screen group has been compared with its recording.

The action trace from stage 1 (screen, action, visible effect) serves as both the build spec and the test oracle.
In the single-session build, and for every agent episode, the agent that makes the work is never the one that
checks it:

| Stage | Made by | Checked by | Gate |
|---|---|---|---|
| Environment reconstruction | `builder` agents, one unit each | `critic` agents, read-only | `check_env.py`, `sweep_controls.py`, `check_ui_text.py`; `fidelity.py` (advisory) |
| Task generation | one `task-builder` per recorded workflow | a `task-critic` that did not write the set | `check_tasks.py`, `task_lint.py`, `walk_golden.py` |
| Done | the orchestrating session | a `validator` that did not build the work | `done_check.py`, `validation_report.py` |
| Episodes | `run_episode.py` | an `auditor` per episode | step-level evidence: screenshot, the model's own words, click replay |

A clone is called verified only with a GREEN script log on the current commit. Everything else is listed under
UNVERIFIED in `STATUS.md`.

## What you get

```
your-clone/
├── server.py               serves the clone and the environment contract below
├── app/                    the rebuilt screens
├── data/seed.json          the seeded state that every reset restores
├── tools/                  the contract tools and golden-path replay
├── CONTRACT.json           the environment contract: start, reset, eval and golden commands
├── STATUS.md               the scoreboard; anything without a GREEN log is listed as UNVERIFIED
└── clone/
    ├── tasks/*.json        goal, golden path and evals, in HealthAdminBench's JSON format
    ├── REPORT.md           the final report
    ├── VALIDATION.md       one row per check, with its newest log
    └── evidence/           GREEN logs (kept local, never shipped)
```

Every clone serves the same four-endpoint contract, so any harness can drive it:

| Endpoint | Does |
|---|---|
| `GET /__bench/health` | Names the contract, the git commit being served, and the app |
| `GET /__bench/state` | Returns the whole app state as JSON; this is what evals read |
| `POST /__bench/reset` | Replaces all state with the seeded initial state; the same seed gives identical state |
| `POST /__bench/clock` | Sets the app clock; the app reads "today" and "now" only from it |

The checks test the clone the way an agent meets it: screenshots at the agent's viewport and clicks at screen
coordinates.

An evaluation task Screen2Bench wrote with Claude Haiku 5.5 for appeals and denials. The agent must decide how to
route a denied claim, and the goal does not reveal the expected decision. The denial code suggests a clinical
appeal, but the billed procedure does not match the diagnosis, so the claim needs coding review:

<p align="center">
  <img src="docs/images/sample-task.png" alt="A generated appeals and denials task: the goal, the hidden correct decision, the golden path in three parts with screens of the reconstructed environment, and the validator passing the golden path and failing the clinical-appeal run" width="100%">
</p>
<p align="center"><sub>The validator has five state-based checks and two rubrics. The golden path passes every state
check, and each tested incorrect outcome fails at least one.</sub></p>

## Inside the plugin

<p align="center">
  <img src="docs/images/architecture.png" alt="Screen2Bench architecture: the orchestrator session with the entry command and four stage skills, the recording, environment, task and validation stages with their agents and checks, and the hooks that gate the stages" width="100%">
</p>
<p align="center"><sub>The orchestrator delegates each stage to agents and scripts. Every builder is paired with an
independent critic, and hooks gate the stages.</sub></p>

### Skills

| Skill | Role |
|---|---|
| `clone-from-videos` | Entry point and playbook: intake, rules, stage order, and lessons from earlier clones |
| `trace-recordings` | Frames and contact sheets from the videos; the action trace that drives the build |
| `build-environment` | The environment contract, seeded state and shared shell first, then screens in parallel; a starter app template |
| `write-tasks` | The task set: plans it from what the recordings show, sends one `task-builder` per recorded workflow and one `task-critic` over the set, and runs the task checks |
| `validate-benchmark` | The check scripts, the episode runner and the audit protocol |

### Agents

| Agent | Role |
|---|---|
| `builder` | Builds one unit (the state and shell, one video's inventory, the catalog, one screen group, or one fix) and commits only its own files |
| `critic` | Compares one group of rebuilt screens with their recordings and writes the list of differences; never edits the app |
| `task-builder` | Writes the tasks for one recorded workflow (goal, golden path, evals) and runs the task checks on them |
| `task-critic` | Reviews a task set it did not write, in the running clone, looking for wrong runs that pass and goals that give the answer away; never edits the tasks |
| `validator` | Runs the check scripts on work it did not build and tries to disprove its claims |
| `auditor` | Labels why one agent episode scored what it did, with step-level evidence |

Clones too large for one context run through two Claude Code workflows, `build`
and `check`, which run the reconstruction, task and verification work as parallel units in one shared checkout.

<details>
<summary><b>Hooks</b>: what holds a build to its stage order</summary>

<br>

The hooks act only inside a clone project (a folder with `clone/config.json`). Elsewhere they do nothing, apart
from `session_context.py` noting the build's start time (in a per-user cache) for a folder that holds recordings
but no clone yet, and
`agent_guard.py` refusing a bench-clone builder or workflow started with no clone in reach.

| Hook (event) | Role |
|---|---|
| `session_context.py` (session start, resume, clear, compaction) | Re-injects the playbook and the build's state: `clone/NOW.md`, and in a single-session build its work list and current stage |
| `guard.py` (before Bash, Monitor, ScheduleWakeup, CronCreate) | Blocks pattern kills, deletions, `git add -A`, AI attribution and foreground waits. Helper agents may run only read-only git |
| `read_guard.py` (before Read, Grep, Bash) | Refuses reading the plugin's own script source; the build runs the script instead |
| `look_guard.py` (before Write, Edit, MultiEdit, NotebookEdit) | Keeps recorded frames out of `app/`, holds the first app write for the survey of the recordings, and holds the lead's own app writes until the shell unit commits |
| `agent_guard.py` (before Agent, Task, Workflow) | Blocks builder spawns and workflows from the wrong folder or without the clone's secrets git hooks installed |
| `post_tool.py` (after Read, Edit, Write, MultiEdit, NotebookEdit or Bash, or its failure) | Logs what the build has looked at (`clone/.hooks/looked.json`) and shows the scoreboard; never refuses |
| `stop_nudge.py` (end of turn) | In a single-session build, holds a stop while the scoreboard lists open gaps or no `State: DONE` line is written (a bounded number of times per commit), and holds DONE while the server, environment or ship gate is RED or missing on the current commit. Elsewhere, asks once while `clone/NOW.md` lists open work |
| `subagent_stop.py` (end of a subagent's turn) | Holds a build or task unit that stops with its work unfinished while the run has room |
| `pre_compact.py` (before compaction) | Tells the compaction what the build must keep |

`build_hold.py`, `guides.py`, `holds.py`, `opening.py` and `worklist.py` are shared modules that these hooks
import. Holds release after a fixed number of refusals or at the run's finish clock, with two exceptions: the
gates hold and the empty-task-set hold on `State: DONE` stay until the problem is fixed or the run nears its
stated limit.

</details>

<details>
<summary><b>Check scripts</b>: the deterministic gates</summary>

<br>

| Script | Checks |
|---|---|
| `check_env.py` | Determinism, reset, answer leaks, debug parameters, broken values, load budget; renders `/` first |
| `reach.py` | Which recorded screens a user can reach from the start page by clicking, never by typing a URL |
| `walk_golden.py` | Replays each task's golden path with real input. Empty, navigation-only and wrong-decision end states must not pass |
| `sweep_controls.py` | Clicks every visible control in every UI state, measured in painted pixels |
| `check_tasks.py`, `task_lint.py` | Task validity, and static lint against the task standard |
| `check_ui_text.py`, `fidelity.py` | Interface text against the recordings; each screen paired with its recorded frame (text recall, layout, SSIM, a side-by-side review sheet) |
| `milestones.py` | 2 to 20 model-free milestones per task, for episode progress summaries |
| `ship_check.sh`, `git_hooks.py` | What ships: no never-ship path is tracked, no recorded frame is copied into the app, and no API key, token or private key is in the tree or its history |
| `run_episode.py` | Runs one agent episode against the clone and writes its trajectory |
| `rank_check.py` | With the original app or a test instance of it: does the clone order agents the way the original does |
| `done_check.py`, `validation_report.py` | The done gate, and `clone/VALIDATION.md` (one row per check, with its newest log) |

The skills' `scripts/` folders also hold build-orchestration helpers: the scoreboard, fan-out briefs, status
and gates. Most scripts print their usage with `--help`.

</details>

Usage details, every hook and the limits are also in [`bench-clone/README.md`](bench-clone/README.md).

## Data in the recordings

A clone copies every recorded value exactly as the frames show it, so everything it ships (tracked files, git
history, the served app and the screenshots sent to an episode model) carries those values. Screen2Bench does not
de-identify, mask or replace them. Record synthetic or de-identified test data, or data you are authorized to
reproduce; the HealthAdminBench applications hold only synthetic data. If a model reads recordings with real patient
data, your organization needs an agreement that covers it.

## Tests

```bash
python3 -m pip install -r requirements-dev.txt
python3 -m playwright install chromium
python3 -m pytest -q tests
```

- **Coverage.** 158 test files cover the hooks, the check and release scripts, and the episode runner, with no
  network access or model calls.
- **Planted defects.** Integration tests serve a small fixture app with planted defects (`tests/fixtures/zoo`,
  catalogued in its `DEFECTS.md`). They check that the scripts go RED on each planted defect and GREEN on the clean
  app.
- **Two browsers.** The zoom tests run on the bundled Chromium and, when Google Chrome is installed, on Chrome too,
  because the two report CSS-zoom geometry differently.
- **CI.** `.github/workflows/ci.yml` runs the suite on Python 3.11 and 3.12, plus `claude plugin validate --strict`
  on the marketplace and the plugin.

<details>
<summary><b>Tests that need private data</b> (CI skips them)</summary>

<br>

- Some tests in 9 files run only when `BENCH_CLONE_ARCHIVE` points at a private archive of past builds.
- One check in `tests/test_holds.py` runs only when `BENCH_CLONE_DRIVER` points at an external build driver.
- One regression test runs only when `BENCH_CLONE_RETRO_TRANSCRIPT` points at a private session transcript.

</details>

## Reproducing the paper

| Setting | Value |
|---|---|
| Applications | HealthAdminBench prior authorization, appeals and denials, DME (synthetic data) |
| Recordings | per application, an application tour and one or two complete workflows |
| Methods | Claude Code with Screen2Bench; Claude Code alone |
| Builds | 2 per method, application and base model (12 per base model) |
| Base models | Claude Opus 5.5, Claude Sonnet 5.5, Claude Haiku 5.5, all at medium effort |
| Claude Code | 2.1.330 |
| Construction request | the same for every build apart from port numbers; Screen2Bench builds receive it after `/bench-clone:clone-from-videos`; given in the paper's appendix |
| Plugin | the frozen development tree that matches 0.59.1 (see [Versions and provenance](#versions-and-provenance)) |
| Judge | Claude Opus 5.5, medium effort, 3 samples per presentation order; prompts in the paper's appendix |

This repository holds the plugin and its tests. The evaluation suite that computed the paper's measures (the
crawler, visual similarity and text match, the judge harness, the working-task validator and the comparison rules),
the builds themselves and the per-pair results are not part of this release.

## Versions and provenance

- **Paper version.** The paper's builds ran a frozen development tree. 0.59.1 (tag `v0.59.1`) matches it file for file: every
  non-Python file is byte-identical apart from `bench-clone/README.md` and two URL fields of `plugin.json`, and every
  Python file is the same code apart from comments, docstrings and the `pass` lines that stand in for some docstrings
  (checked by comparing syntax trees; the frozen tree is not part of this repository).
- **0.59.2.** Renames the `verify-benchmark` skill to `validate-benchmark` and the `verifier` agent to `validator`,
  the names the paper uses, and no check or threshold changes; the scored builds ran the old names.
- **0.59.0 and 0.59.1.** 0.59.0 removes the personal-data hiding (the replacement data, the personal-data scans and
  holds, and the `phi-reviewer` agent), so recorded values ship verbatim. 0.59.1 fixes three checks that reported
  working screens as missing. 0.57 and 0.58 were development versions and were never released.
- **[CHANGELOG.md](CHANGELOG.md)** records every version and what it changed.
- **In-sample results.** The plugin was developed on the paper's three applications, so its results there are
  in-sample. [PROVENANCE.md](PROVENANCE.md) records what that development loop put into the plugin.

## Limits

- **The whole framework was tested, not each part.** The paper compares the complete plugin with Claude Code alone;
  it does not isolate what each component, such as the critic and validation agents, contributes.
- **Video shows only what happened.** Hover states, keyboard shortcuts and timing are not visible in a recording.
  The build decides them and lists each under *Open questions*.
- **Rubric evals need a harness.** The bundled scripts skip `llm_judge` evals. Score them with a harness that runs
  them, such as HealthAdminBench's.
- **Browser-only state needs a mirror.** Apps that keep state only in the browser need a small server mirror to
  serve the contract.
- **Fidelity is measured against the recordings.** `fidelity.py` compares the reconstructed environment with the
  recordings, not with the original application. It warns; it does not gate. When it was introduced (0.6.0), its
  WARN named 22 of 25 held-out injected defects (renamed or removed labels, moved panels, removed controls), with 3
  false alarms in 50 rerun pairs.
- **Ranking agents needs the original.** Whether a reconstructed environment ranks agents like the original can only
  be checked against the original (`rank_check.py`); passing every internal check does not show it. Replaying nine
  models' stored episodes on two fax-portal builds that both passed the checks of the 0.6 era, one build kept 7 of 10
  separated model pairs and the other separated none.

## Citation

If you use Screen2Bench, please cite the paper:

```bibtex
@misc{maheshwari2026screen2benchscreenrecordingsfaithful,
      title={Screen2Bench: From Screen Recordings to Faithful and Verifiable Computer-Use Benchmarks},
      author={Yash Maheshwari and Kaustubh D. Dhole and Suhana Bedi and Nigam H. Shah},
      year={2026},
      eprint={2611.39246},
      archivePrefix={arXiv},
      primaryClass={cs.MA},
      url={https://arxiv.org/abs/2611.39246},
}
```

## License

Released under the MIT License; see [LICENSE](LICENSE).
