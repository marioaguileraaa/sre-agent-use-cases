# Third-party notices

## dolevshor/azure-orphan-resources

The detection logic of the `orphaned-resources` recipe (in `src/kit_1_catalog.py`, and in every tool generated from it)
is adapted from the Azure Resource Graph queries of the Azure Orphaned Resources Workbook,
<https://github.com/dolevshor/azure-orphan-resources>. The queries were rewritten as one read-only scan and checked live
before they were kept; the workbook's delete action is not part of this recipe.

```text
MIT License

Copyright (c) 2023 Dolev Shor

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Fonts

The fonts embedded in generated reports are under the SIL Open Font License; their texts are in
[`src/fonts-OFL.txt`](src/fonts-OFL.txt).
