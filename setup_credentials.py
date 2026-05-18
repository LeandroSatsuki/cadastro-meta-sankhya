import getpass

import keyring


def main():
    service_name = "sankhya_api"

    print("=" * 50)
    print("Configuração segura de credenciais do Sankhya")
    print("=" * 50)

    username = input("Digite o SANKHYA_USER: ").strip()
    if not username:
        print("Usuário é obrigatório.")
        return

    password = getpass.getpass("SANKHYA_PASSWORD: ")
    if password:
        keyring.set_password(service_name, f"{username}_PASSWORD", password)

    appkey = getpass.getpass("SANKHYA_APPKEY: ")
    if appkey:
        keyring.set_password(service_name, f"{username}_APPKEY", appkey)

    token = getpass.getpass("SANKHYA_TOKEN: ")
    if token:
        keyring.set_password(service_name, f"{username}_TOKEN", token)

    secret = getpass.getpass("SANKHYA_SECRET: ")
    if secret:
        keyring.set_password(service_name, f"{username}_SECRET", secret)

    print("Credenciais salvas com sucesso no cofre do Windows.")


if __name__ == "__main__":
    main()
