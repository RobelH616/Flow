"""A stand-in for fairseq, which rvc-python imports only to load the HuBERT feature model (fairseq has no Windows
build without a C++ compiler). It loads the same model from RVC's official transformers export
(lj1995/VoiceConversionWebUI hubert_base/) and answers the two calls rvc-python makes: extract_features(source,
padding_mask, output_layer) and final_proj. Used only by tools/hub/rvc_voice.py, inside .hub/voice/venv."""
