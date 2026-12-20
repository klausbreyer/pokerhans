import Config

if url = System.get_env("DATABASE_URL") do
  uri = URI.parse(url)

  # Hetzner hosts verify against the bundled CA. The server certificate is a
  # wildcard, so the hostname check needs the HTTPS match function.
  ssl =
    cond do
      String.ends_with?(uri.host || "", ".your-database.de") ->
        [
          verify: :verify_peer,
          cacertfile: Path.join(:code.priv_dir(:pokerhans), "certs/hetzner-postgresql-ca.pem"),
          customize_hostname_check: [
            match_fun: :public_key.pkix_verify_hostname_match_fun(:https)
          ]
        ]

      config_env() == :prod ->
        true

      true ->
        false
    end

  # Ecto lets an `ssl` URL parameter override this setting, so drop it when
  # TLS is required. `ssl=false` in DATABASE_URL cannot turn TLS off.
  url =
    if ssl && uri.query do
      query =
        uri.query
        |> URI.query_decoder()
        |> Enum.reject(&match?({"ssl", _}, &1))
        |> URI.encode_query()

      URI.to_string(%{uri | query: if(query == "", do: nil, else: query)})
    else
      url
    end

  config :pokerhans, Pokerhans.Repo, url: url, ssl: ssl
end

config :pokerhans,
  port: String.to_integer(System.get_env("PORT", "4000")),
  secure_cookie: config_env() == :prod,
  secret_key_base:
    System.get_env("SECRET_KEY_BASE") ||
      if(config_env() == :prod,
        do: raise("SECRET_KEY_BASE is required"),
        else: String.duplicate("development-only", 5)
      )

if config_env() == :prod and !System.get_env("DATABASE_URL") do
  raise "DATABASE_URL is required"
end
