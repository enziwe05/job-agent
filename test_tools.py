from dotenv import load_dotenv
from anthropic import Anthropic

load_dotenv()
client = Anthropic()

tools = [
    {
        "name": "get_word_count",
        "description": "Counts the number of words in a piece of text. Use this whenever you need to know how many words something contains.",
        "input_schema": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "The text to count words in"
                }
            },
            "required": ["text"]
        }
    }
]

def get_word_count(text):
   return len(text.split())

question = question = "What is the capital of France?"
# Start the conversation with the user's question
messages = [{"role": "user", "content": question}]

# Keep going until Claude stops asking for tools
while True:

    # Send the whole conversation + the tool menu to Claude
    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=1000,
        tools=tools,
        messages=messages
    )

    # Claude replied with plain text = it's finished, print and stop
    if response.stop_reason != "tool_use":
        print(response.content[0].text)
        break

    # Save Claude's tool request into the conversation
    messages.append({"role": "assistant", "content": response.content})

    # Run every tool Claude asked for and collect the results
    tool_results = []
    for block in response.content:
        if block.type == "tool_use":

            # Match the tool name to the real function
            if block.name == "get_word_count":
                result = get_word_count(block.input["text"])

            # Package the result with the id it belongs to
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": str(result)
            })

    # Send all results back as the next turn, then loop again
    messages.append({"role": "user", "content": tool_results})


"""AI Engineer Intern
    Taxbot
    4.0
    4.0 out of 5 stars
    South Africa
    Remote
    From R100 an hour - Part-time, Internship
    &nbsp;
    Job details
    Here’s how the job details align with your profile.
    Pay

    From R100 an hour
    Job type

    Part-time

    Internship
    &nbsp;
    Location
    South Africa
    &nbsp;
    Full job description
    Company Description

    Taxbot is a generative AI platform built on South African tax legislation, delivering accurate, secure, and POPIA-compliant tax insights. Designed for professionals and organizations, it simplifies complex tax compliance through trusted AI solutions.

    Role Description

    The generative AI engineer Internship (Remote) will support the improvement and optimization of TaxBot by mapping client workflows, identifying fundamental improvement opportunities, documenting implementation plans, and assisting with onboarding and training of new recruits. The role also involves collaborating with product teams, testing use cases, analyzing user feedback, and recommending improvements for the model.

    Qualifications

    * Ability to analyze workflows and help improve current workflows to optimise accuracy and efficiency.

    * Basic/advanced understanding of AI,RAG, software tools, and APIs.

    * Ambition

    * Strong coding skills/understanding to help improve functionality of application

    * Comfortable working in a remote, collaborative team.

    * Curious, analytical, and eager to learn.

    Pay: From R100,00 per hour

    Work Location: Remote



    """