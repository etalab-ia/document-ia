"""Dashboard page with interactive visualizations."""

import streamlit as st
from document_ia_evals.components.auth_ui import enforce_page_auth
from document_ia_evals.utils.config import config

# Page configuration
st.set_page_config(
    page_title=f"Home | {config.APP_TITLE}",
    page_icon="📊",
    layout=config.LAYOUT,  # pyright: ignore [reportArgumentType]
)


def main():
    """Main dashboard page function."""
    enforce_page_auth(required_role="admin")

    # Main content
    st.title("🏠 Welcome to Document IA Evals")

    features = [
        "- Execute a workflow on a document",
        "- Retrieve results of an execution",
    ]
    if config.ENABLE_EVALS:
        features.extend(
            [
                "- Create ground truth",
                "- Create new predictions",
            ]
        )
    features_markdown = "\n".join(features)

    st.markdown(
        f"### Main features\n{features_markdown}\n\n"
        "### Quick Start\n\n"
        "```bash\n"
        "# Install dependencies\n"
        "poetry install\n\n"
        "# Run the application\n"
        "poetry run streamlit run src/document_ia_evals/app.py\n"
        "```"
    )

    if config.ALLOW_INSECURE_REQUESTS is True:
        st.info(
            f"⚠️ ALLOW_INSECURE_REQUESTS is {config.ALLOW_INSECURE_REQUESTS}. It is used to bypass ssl certificate verification when using LabelStudio behind a VPN."
        )


if __name__ == "__main__":
    main()
