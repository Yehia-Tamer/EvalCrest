from evalcrest.llm.cost import ModelPrice

# Checked on 2026-12-09.
# Groq: free plan (no card), so no charge. Paid Developer-plan prices are on console.groq.com.
# OpenRouter: ":free" model variants cost $0.
PRICES: dict[str, ModelPrice] = {
    "openai/gpt-oss-120b": ModelPrice(input_per_mtok=0.0, output_per_mtok=0.0),
    "nvidia/nemotron-3-ultra-550b-a55b:free": ModelPrice(input_per_mtok=0.0, output_per_mtok=0.0),
}
