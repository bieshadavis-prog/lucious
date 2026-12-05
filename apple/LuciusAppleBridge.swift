import Foundation
import FoundationModels
import FoundationModelsUtilities

/// LUCIUS bridge, following Apple's foundation-models-utilities patterns:
/// - ChatCompletionsLanguageModel talks to any chat-completions server.
///   LUCIUS v5.3 exposes exactly that API at /v1, so an Apple app can use LUCIUS
///   (backed by Gemini or LUCIUS's local brain) as its hosted model.
/// - History management + Skills patterns from the same package are mirrored
///   server-side in LUCIUS (/api/history/compress, /api/skills).
struct LUCIUSAppleBridge {
    let luciusBaseURL: URL

    init(luciusBaseURL: URL = URL(string: "http://localhost:8000/v1")!) {
        self.luciusBaseURL = luciusBaseURL
    }

    func makeSession() -> LanguageModelSession {
        let model = ChatCompletionsLanguageModel(
            name: "lucius-v5",
            url: luciusBaseURL,
            supportsGuidedGeneration: false
        )
        return LanguageModelSession(model: model)
    }

    func ask(_ prompt: String) async throws -> String {
        let session = makeSession()
        let response = try await session.respond(to: prompt)
        return response.content
    }
}
