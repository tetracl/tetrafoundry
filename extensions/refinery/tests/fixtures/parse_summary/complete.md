Closes #14

## Acceptance rows covered
- A1

## What was achieved
Implemented the summary parser and command-line entry point for the example project.

## Approach and why
Used a single-pass line scanner with explicit heading matching so order and level checks never guess.

## Tried and dropped
Regular expressions over the full document were dropped because fenced code blocks can contain heading-like lines.

## Known issues and risks
None.

## Checks run
- quick and full tiers passed
