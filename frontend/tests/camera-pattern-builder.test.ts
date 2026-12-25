import { describe, expect, it } from "vitest";

import {
  autoInferCameraRule,
  buildRuleFromTokenClick,
  extractFileNameOnly,
  testCameraPattern,
  tokenizeFileName,
} from "../src/modules/camera/patternBuilder";

describe("smart camera filename-to-regex builder", () => {
  it("strips Windows and Unix folder paths cleanly", () => {
    expect(extractFileNameOnly(`"E:\\Day1\\A-Cam\\A003_C012_0628.mov"`)).toBe("A003_C012_0628.mov");
    expect(extractFileNameOnly("/Volumes/CardB/B012_001.MXF")).toBe("B012_001.MXF");
  });

  it("auto-infers standard cinema reel naming (A003 -> A, B012 -> B)", () => {
    const inferred = autoInferCameraRule("A003C012_240628_R1AB.mxf");
    expect(inferred).not.toBeNull();
    expect(inferred!.extracted).toBe("A");
    expect(testCameraPattern(inferred!.pattern, "B099C001_240628_X2CD.mxf").value).toBe("B");
  });

  it("auto-infers CAM / Camera prefixes across variants", () => {
    const camUnder = autoInferCameraRule("20260512_CAM_B_001.mp4");
    expect(camUnder?.extracted).toBe("B");
    expect(testCameraPattern(camUnder!.pattern, "20260512_CAM_C_099.mp4").value).toBe("C");

    const camCompact = autoInferCameraRule("Show_CamA-004.mov");
    expect(camCompact?.extracted).toBe("A");
    expect(testCameraPattern(camCompact!.pattern, "Show_CamD-010.mov").value).toBe("D");

    const camNum = autoInferCameraRule("Interview_Camera02_Clip1.mov");
    expect(camNum?.extracted).toBe("02");
    expect(testCameraPattern(camNum!.pattern, "Interview_Camera05_Clip9.mov").value).toBe("05");
  });

  it("auto-infers Chinese camera naming styles (A机 / 1号机 / 机位B)", () => {
    const cnA = autoInferCameraRule("主舞台_B机_003.mp4");
    expect(cnA?.extracted).toBe("B");
    expect(testCameraPattern(cnA!.pattern, "主舞台_C机_009.mp4").value).toBe("C");

    const cnNum = autoInferCameraRule("1号机_开场.mov");
    expect(cnNum?.extracted).toBe("1");
    expect(testCameraPattern(cnNum!.pattern, "3号机_采访.mov").value).toBe("3");

    const cnPrefix = autoInferCameraRule("Day1_机位A_012.mov");
    expect(cnPrefix?.extracted).toBe("A");
    expect(testCameraPattern(cnPrefix!.pattern, "Day2_机位2_099.mov").value).toBe("2");
  });

  it("auto-infers isolated single-letter segments between delimiters", () => {
    const inferred = autoInferCameraRule("Day1_B_0012.mov");
    expect(inferred?.extracted).toBe("B");
    expect(testCameraPattern(inferred!.pattern, "Day2_C_0088.mov").value).toBe("C");
  });

  it("synthesizes generalized regex when clicking any token in a custom filename", () => {
    const sample = "2026_LiveShow_M2_Clip008.mov";
    const tokens = tokenizeFileName(sample);
    const mToken = tokens.find((t) => t.text === "M");
    const digitToken = tokens.find((t) => t.text === "2");
    expect(mToken).toBeDefined();
    expect(digitToken).toBeDefined();

    // Clicking "2" right after "M" generalizes to M<digits>
    const builtDigit = buildRuleFromTokenClick(sample, digitToken!.index);
    expect(builtDigit).not.toBeNull();
    expect(builtDigit!.extracted).toBe("2");
    expect(testCameraPattern(builtDigit!.pattern, "2026_LiveShow_M4_Clip015.mov").value).toBe("4");

    // Clicking a delimiter-bounded segment generalizes across different project names
    const segSample = "TVC_Stage_X_01.mov";
    const segTokens = tokenizeFileName(segSample);
    const xToken = segTokens.find((t) => t.text === "X");
    const builtSeg = buildRuleFromTokenClick(segSample, xToken!.index);
    expect(builtSeg?.extracted).toBe("X");
    expect(testCameraPattern(builtSeg!.pattern, "Other_Room_Z_99.mov").value).toBe("Z");
  });

  it("does not split ordinary words starting with cam like Campus", () => {
    const tokens = tokenizeFileName("Campus_B_001.mov");
    expect(tokens[0]?.text).toBe("Campus");
    const inferred = autoInferCameraRule("Campus_B_001.mov");
    expect(inferred?.extracted).toBe("B");
  });

  it("reports invalid regex syntax safely", () => {
    const res = testCameraPattern("^(?P<camera>[A-Z", "A003.mov");
    expect(res.valid).toBe(false);
    expect(res.matched).toBe(false);
  });
});
