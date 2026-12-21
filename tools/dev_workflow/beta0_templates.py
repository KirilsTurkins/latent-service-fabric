"""Authenticated beta.0 template roots, for offline migration only.

These are the template.json member digests from the published developer
selection, never authorities for launching the old compiler or installer.
"""
from .common import digest, encode, require

SOURCE = 'f87e92303dc9e8c8e3fc59211eca8fec0e42f29a'
ROOTS = {
    ('c', 'greeting'): ('my-greeting', '38e71d85e1a5118b2f7ae631a7f0cc4bfa649eb25cfa0c9cfcb5c3fbbf5376b7'),
    ('c', 'order-draft'): ('order-draft-c', '63dea22222143fab318b5b70c2832d2d6c556d1cb4043d65ff094de1e4e954c2'),
    ('c', 'shipping'): ('my-shipping', '5cc25907850228ef9adde255eb039db035d4a5a7f5c4c01c61d9ea11daa7643f'),
    ('c', 'transactional-aggregate'): ('my-transactional-aggregate', 'cf977d63f378da1c1fdef3264328afa87946ac7910a2f722f0a37d19477b2e87'),
    ('c', 'word-count'): ('my-word-count', 'f7cc085032d5aded14fa3b0e7ec04d31a15ca4b7573a218df8ba85f0abeae2fd'),
    ('dotnet', 'greeting'): ('my-greeting', '152f260a7892b158f274a4e647f6985ad845274ab565f9f241deabd801b8275e'),
    ('dotnet', 'order-draft'): ('order-draft-dotnet', '51791dd4149c98400847420b4a9880525ba29b5ea0281e98d568ded73112728f'),
    ('dotnet', 'shipping'): ('my-shipping', 'a094a02543985bcb32ba093c6af9060db1753e8297ebed46c6859168127bb977'),
    ('dotnet', 'task-delay'): ('my-task-delay', '80ba66a80bee7a7ecb27c5382287be671374d5fcabbda603a6554f2369c1526a'),
    ('dotnet', 'transactional-aggregate'): ('my-transactional-aggregate', 'efe01f487494b40cbdff6df3a682cc97c33e26de36cf0343525d44cf88c8192f'),
    ('dotnet', 'word-count'): ('my-word-count', 'f63657c99c62783d4e0ceb65eea1d76c2388891ee5d4b5d7ad0c6a47c776652d'),
    ('go', 'greeting'): ('my-greeting', '102812813bc6a4bf124474b920fa96f3cacc52c0a191a37b8e683d885ef35a6e'),
    ('go', 'order-draft'): ('order-draft-go', '0ef6d803a402ce10831575ce49dd1ae49d03e3a27ddb7d3479abfc546fe7d583'),
    ('go', 'shipping'): ('my-shipping', '78db6a3ed18e92ca351344f07bbf8b5788e4b0da897101987102c6d1921dce79'),
    ('go', 'transactional-aggregate'): ('my-transactional-aggregate', 'd47d4be24c38dbdbec018c8d01229b558a68143dbfcec032c4c25f6b87333a3e'),
    ('go', 'word-count'): ('my-word-count', 'f0480cd04caacb5aaa1df13b4dd2c78f63e1bdad3cb630daf01fcecd0b42ed41'),
    ('java', 'greeting'): ('my-greeting', 'a5f9d24a33a9733eaa2af36d5cf8da4cad54296b4b5060d3a59f32b6ab3e51aa'),
    ('java', 'order-draft'): ('order-draft-java', '93a238df0f6ba52bd45b8c4e0018e40a956ad2b95285ce35236adddf932eba7f'),
    ('java', 'shipping'): ('my-shipping', 'a78f0a0efa4dd3a67d26a6d0c3591baaad4d65aab079cba45832bc31df0fb02c'),
    ('java', 'transactional-aggregate'): ('my-transactional-aggregate', '8f006d19fb4ca25b85d7c134107d4d1ff802009a5ecbd2206c68350f6edd2f88'),
    ('java', 'word-count'): ('my-word-count', '9dd0ce7ada6ee03d41ae7b240ca58330ee15287ea556a4edcefa0bbd330a88af'),
    ('rust', 'greeting'): ('my-greeting', '8881558527fa133348af2a197ec4e82cd1bf8ce8f9d748714ae6290572c4954d'),
    ('rust', 'order-draft'): ('order-draft-rust', '12f142467d838bb3aa6e1eb4ee063e7e29d21fe83e01a34244cbe767a0389018'),
    ('rust', 'shipping'): ('my-shipping', '8416bacc59f520096abf431cdacb28072d6135f66fdb4804b2684f0e2e540a30'),
    ('rust', 'transactional-aggregate'): ('my-transactional-aggregate', '29b335ce648ac120365eed1bbc61520b591798c4f162934b47c2f1f42c91f8a4'),
    ('rust', 'word-count'): ('my-word-count', '0cb1fa2b32d13db9dbee00d7a93b9fa84c64e3aa4be92f8638d71066b0df338d'),
    ('typescript', 'greeting'): ('my-greeting', '1df75dcb1bcb51fb61426f8beec7affb97384d251196e0655a6b8fcda25c628c'),
    ('typescript', 'order-draft'): ('order-draft-typescript', 'fdd17e6ad559c5c3195c59dcb5156ae039a926d72fedcc233cb942316a1f8ddb'),
    ('typescript', 'shipping'): ('my-shipping', '18a24e9d30e19e0352a7ce9b00ef1dd917f194b397c9145e6394459da49fa2c7'),
    ('typescript', 'transactional-aggregate'): ('my-transactional-aggregate', '24602d7739cab0479617a1cefac14e06a3ec8bb333d2f2dbae6aa993bfb89772'),
    ('typescript', 'word-count'): ('my-word-count', '430f270970ea3767dec53115a7060fe0ee536219653339316001cdd176ccd0cc'),
}


def identify(descriptor, record):
    require(descriptor['template']['revision'] == SOURCE, 'unsupported beta source, keep the original toolchain')
    for (language, template), (name, identity) in ROOTS.items():
        if language != descriptor['language']:
            continue
        normalized = dict(descriptor, name=name, tenant='examples', service='examples/' + name)
        original = {'schemaVersion': 'latent.dev.template.v1', 'project': normalized, 'snapshot': record}
        if digest(encode(original)) == 'sha256:' + identity:
            return template
    require(False, 'snapshot.json or latent.project.json differs from the signed beta.0 template, preserve the original')
