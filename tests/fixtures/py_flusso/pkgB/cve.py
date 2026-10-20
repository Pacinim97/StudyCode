def cerca(base, host):
    return [v for v in base if confronta(v, host)]


def confronta(voce, host):
    return voce == host
