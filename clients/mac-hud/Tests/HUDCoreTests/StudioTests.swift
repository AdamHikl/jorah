import Foundation
import Testing
@testable import HUDCore

private func json(_ s: String) -> Data { Data(s.utf8) }

private let phrasesJSON = """
{"schema":"jorah-video/phrases@1","phrases":[
 {"id":"p0001","clip":"c01","start":0.5,"end":2.0,"text":"Hi, I'm Adam.","word_range":[0,2],"script_line":1},
 {"id":"p0002","clip":"c01","start":2.6,"end":4.0,"text":"um so","cluster":"r01"},
 {"id":"p0003","clip":"c01","start":4.5,"end":7.5,"text":"This is Jorah.","cluster":"r01","last_in_cluster":true}]}
"""

private func bundle(selection: String = #"{"schema":"jorah-video/selection@1","target_seconds":480,"segments":[{"phrase_ids":["p0001"]},{"phrase_ids":["p0003"]}]}"#,
                    overrides: String = "null", extra: String = "") -> Data {
    json("""
    {"schema":"jorah-studio/project@1","slug":"intro-video-1","clips":{"c01":"done","c02":"waiting","bad":"done"},"colors":{"c01":"hlg"},
     "phrases":\(phrasesJSON),"selection":\(selection),"overrides":\(overrides),"notes":null,
     "gates":null,"leak_gate":null,"pack":null\(extra)}
    """)
}

@Suite struct StudioTests {
    @Test func slugsAndVideos() {
        #expect(StudioSlug.isValid("intro-video-3"))
        #expect(!StudioSlug.isValid("../etc"))
        #expect(!StudioSlug.isValid("Intro"))
        #expect(!StudioSlug.isValid("-x"))
        #expect(StudioSlug.isValidClip("c01"))
        #expect(!StudioSlug.isValidClip("c1/"))
        #expect(StudioSlug.video(of: "intro-video-3") == "intro-video")
        #expect(StudioSlug.video(of: "intro") == "intro")
        #expect(StudioSlug.video(of: "intro-") == "intro-")
    }

    @Test func workerStopsAreNeverReady() throws {
        let p = try StudioProjects.parse(json("""
        {"schema":"jorah-studio/projects@1","free_bytes":1,"worker_unknown":"the media worker isn't running","projects":[
         {"slug":"a-1","worker":{"stage":"review","state":"ready","review_ready":true,"message":"ready",
                                  "render":{"thumbnails":"missing"}}},
         {"slug":"b-1","worker":{"stage":"leak_gate","state":"stopped","review_ready":true,
                                  "message":"leak gate unknown: the denylist is empty"}},
         {"slug":"c-1","worker":{"stage":"render","state":"done"}},
         {"slug":"d-1","worker":{"stage":"elsewhere","state":"ready","review_ready":true}},
         {"slug":"e-1"}]}
        """))
        let w = p.projects.map(\.worker)
        #expect(w[0].value?.reviewReady == true)
        #expect(w[0].value?.label == "ready for review")
        #expect(w[0].value?.thumbnails == "missing")
        #expect(w[1].value?.reviewReady == false)
        #expect(w[1].value?.label == "stopped at leak gate")
        #expect(w[2].value?.state == .unknown("worker says done"))
        #expect(w[3].value?.reviewReady == false)
        #expect(w[4] == .unknown("the media worker isn't running"))
        #expect(p.workerProblem == "the media worker isn't running")
    }

    @Test func projectsKeepUnknownApart() throws {
        let p = try StudioProjects.parse(json("""
        {"schema":"jorah-studio/projects@1","free_bytes":"unknown","projects":[
         {"slug":"b-video-1","intake":"ask","questions":["c01: weak sync peak"],"cut":"needs_selection"},
         {"slug":"a-video-1","intake":"strange"},
         {"slug":"../x","intake":"ready"}]}
        """))
        #expect(p.projects.map(\.slug) == ["a-video-1", "b-video-1"])
        #expect(p.projects[0].intake == .unknown("intake says strange"))
        #expect(p.projects[0].cut == .unknown("no rough cut yet"))
        #expect(p.projects[1].intake == .ask)
        #expect(p.projects[1].questions == ["c01: weak sync peak"])
        #expect(p.freeBytes == .unknown("free space unreadable"))
        #expect(p.projects[0].worker == .unknown("the media worker hasn't seen this take"))
        #expect(p.workerProblem == nil)
        #expect(throws: StudioParseError.wrongSchema("other")) { try StudioProjects.parse(json(#"{"schema":"other"}"#)) }
        #expect(throws: StudioParseError.notJSON) { try StudioProjects.parse(json("[1]")) }
    }

    @Test func cutMarksFromSelection() throws {
        let b = try StudioBundle.parse(bundle())
        let plan = try #require(b.cut.value)
        #expect(plan.mark("p0001") == .kept)
        #expect(plan.mark("p0002") == .cut)
        #expect(plan.keptSeconds == 1.5 + 3.0)
        #expect(plan.phrases[2].lastInCluster)
        #expect(plan.phrases[0].scriptLine == 1)
        #expect(b.clips == .known(["c01": true, "c02": false]))
        #expect(b.colors == ["c01": "hlg", "c02": "unknown"])
    }

    @Test func untickWritesCutAndTickBackRemovesIt() throws {
        var plan = try #require(try StudioBundle.parse(bundle()).cut.value)
        plan.toggle("p0003")
        #expect(plan.mark("p0003") == .cutByAdam)
        #expect(plan.overrides.cut == ["p0003"])
        plan.toggle("p0002")
        #expect(plan.mark("p0002") == .keptByAdam)
        plan.toggle("p0003")
        #expect(plan.mark("p0003") == .kept)
        #expect(plan.overrides.cut.isEmpty)
        #expect(plan.overrides.keep == ["p0002"])
        plan.toggle("p9999")  // not a phrase: nothing changes
        #expect(plan.overrides.keep == ["p0002"])
    }

    @Test func overridesBodyMatchesRoughCutAndKeepsPad() throws {
        var plan = try #require(try StudioBundle.parse(bundle(overrides: #"{"schema":"jorah-video/overrides@1","cut_phrases":[],"keep_phrases":[],"pad_ms":{"p0001":[120,80]}}"#)).cut.value)
        plan.toggle("p0003")
        plan.toggle("p0002")
        plan.toggle("p0001")
        let o = try #require(try JSONSerialization.jsonObject(with: plan.overridesBody()) as? [String: Any])
        #expect(o["schema"] as? String == "jorah-video/overrides@1")
        #expect(o["cut_phrases"] as? [String] == ["p0001", "p0003"])  // phrase order
        #expect(o["keep_phrases"] as? [String] == ["p0002"])
        #expect((o["pad_ms"] as? [String: [Int]])?["p0001"] == [120, 80])
    }

    @Test func noSelectionIsUnknownNotCut() throws {
        var plan = try #require(try StudioBundle.parse(bundle(selection: "null")).cut.value)
        #expect(plan.jorah == .unknown("Jorah hasn't picked the cut yet"))
        #expect(plan.mark("p0001") == .unknown)
        #expect(plan.keptSeconds == nil)
        plan.toggle("p0001")
        #expect(plan.mark("p0001") == .keptByAdam)
        plan.toggle("p0001")
        #expect(plan.mark("p0001") == .cutByAdam)
    }

    @Test func badOverridesAreNotEdited() throws {
        let both = try StudioBundle.parse(bundle(overrides: #"{"cut_phrases":["p0001"],"keep_phrases":["p0001"]}"#))
        #expect(both.cut.reason?.contains("not editing") == true)
        let schema = try StudioBundle.parse(bundle(overrides: #"{"schema":"jorah-video/overrides@9"}"#))
        #expect(schema.cut.value == nil)
    }

    @Test func missingPartsAreUnknown() throws {
        let b = try StudioBundle.parse(json(#"{"schema":"jorah-studio/project@1","slug":"x-1","unknown":{"phrases":"the transcript hasn't run"}}"#))
        #expect(b.cut == .unknown("the transcript hasn't run"))
        #expect(b.clips.value == nil)
        #expect(b.gates.quality.value == nil)
        #expect(b.gates.leak.value == nil)
        #expect(b.pack == .unknown("no upload pack in the outbox yet"))
        #expect(b.notes == .known([]))
    }

    @Test func gatesBothLeakShapes() {
        let q: Any = ["schema": "jorah-video/gates@1", "gates": [["name": "duration", "status": "pass", "detail": ""],
                                                                 ["name": "loudness", "status": "weird", "detail": "x"]]]
        let leakFlat: Any = ["schema": "jorah-media/leak-gate@1", "status": "fail",
                             "hits": [["rule": "ipv4", "source": "frame", "at": 83.4, "hint": "line 2"]]]
        let g = GateResults.parse(quality: q, leak: leakFlat)
        #expect(g.quality.value?.map(\.status) == [.pass, .unknown("status weird")])
        #expect(g.leak.value?.status == .fail)
        #expect(g.leakHits == ["1:23.4 frame ipv4: line 2"])
        let nested = GateResults.parse(quality: nil, leak: ["leak": ["status": "pass", "hits": [Any](), "sha256": "ab"]])
        #expect(nested.leak.value?.status == .pass)
        let odd = GateResults.parse(quality: ["schema": "x"], leak: ["schema": "y", "status": "pass"])
        #expect(odd.quality.value == nil)
        #expect(odd.leak.value == nil)
    }

    @Test func packText() {
        let p = UploadPack.parse(["name": "2026-11-30-intro", "titles": ["1. One", "2. Two", "3. Three"], "description": "D",
                                  "tags": "ai, jorah", "thumbnails": ["thumbnail-1.jpg", "../x.png"], "video_sha256": "abc"])
        #expect(p.value?.thumbnails == ["thumbnail-1.jpg"])
        #expect(UploadPack.bareTitle("2. Two words") == "Two words")
        #expect(UploadPack.bareTitle("No number") == "No number")
        #expect(UploadPack.parse(["name": 1]).value == nil)
    }

    @Test func notesRoundTrip() throws {
        let notes = [ProxyNote(id: "n2", clip: "c01", t: 12.34, text: "cut the cough"), ProxyNote(id: "n1", clip: "c01", t: 3, text: "a")]
        let back = ProxyNotes.parse(try JSONSerialization.jsonObject(with: ProxyNotes.encoded(notes)))
        #expect(back?.map(\.id) == ["n1", "n2"])
        #expect(back?[1].t == 12.3)
        #expect(ProxyNotes.clean("  two\nlines ") == "two lines")
        #expect(ProxyNotes.clean(" \n ") == nil)
        #expect(ProxyNotes.clean(String(repeating: "x", count: 900))?.count == ProxyNotes.maxText)
        #expect(ProxyNotes.parse(["schema": "jorah-video/notes@1", "notes": [["id": "n"]]]) == nil)
    }

    @Test func timecodes() {
        #expect(timecode(83.4) == "1:23.4")
        #expect(timecode(0) == "0:00.0")
        #expect(timecode(59.96) == "1:00.0")
        #expect(timecode(-1) == "?:??")
    }

    @Test func pathsOnlyTakeCheckedParts() throws {
        let base = try #require(StudioPaths.base("https://pc.example.ts.net:43241"))
        #expect(StudioPaths.proxy(base: base, slug: "intro-1", clip: "c02")?.absoluteString == "https://pc.example.ts.net:43241/v1/projects/intro-1/proxy/c02")
        #expect(StudioPaths.proxy(base: base, slug: "../x", clip: "c02") == nil)
        #expect(StudioPaths.thumbnail(base: base, slug: "intro-1", name: "thumbnail-4.jpg") == nil)
        #expect(StudioPaths.base("http://pc.example.ts.net") == nil)
        #expect(StudioPaths.base("http://127.0.0.1:43240") != nil)
        #expect(StudioPaths.base("https://u:p@pc.example") == nil)
        #expect(StudioPaths.base("https://pc.example/v1?x=1") == nil)
        #expect(StudioPaths.authorization(token: "short") == nil)
        #expect(StudioPaths.authorization(token: String(repeating: "a", count: 43) + "\n") == "Bearer " + String(repeating: "a", count: 43))
        #expect(StudioPaths.authorization(token: String(repeating: "a", count: 40) + " b") == nil)
    }
}
